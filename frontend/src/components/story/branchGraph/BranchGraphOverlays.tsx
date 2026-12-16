import React from "react";
import {
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Compass,
  Crosshair,
  Eye,
  EyeOff,
  GitBranch,
  Layers,
  MapPin,
  Maximize2,
  Minimize2,
  Navigation,
  ScrollText,
  Sparkles,
  Trash2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import {
  MAX_GRAPH_ZOOM,
  MIN_GRAPH_ZOOM,
  type BranchGraphModel,
  type BranchGraphNode,
  type EpisodeGroupMeta,
  type EpisodeSummaryVariant,
} from "../branchGraphLayout";
import type { CampaignRecord, CharacterRecord } from "../../../types";
import { resolvePovActorBadge } from "../../../utils/povFeedHelpers";
import { formatEpisodeRange, truncateInline } from "./branchGraphTextHelpers";
import { isDeletableBranchGraphNode } from "./branchGraphDeleteHelpers";
import {
  getTurnNotableSummary,
  getTurnProsePreview,
  getTurnUserPreview,
  getTurnWorldTimestamp,
} from "../../../utils/turnTree";

export interface BranchGraphToolbarProps {
  model: BranchGraphModel;
  showAllSwipes: boolean;
  zoom: number;
  onToggleAllEpisodes: () => void;
  onToggleShowAllSwipes: () => void;
  onZoomStep: (nextZoom: number) => void;
  onFitGraph: () => void;
  onCenterOnActive: () => void;
}

export const BranchGraphToolbar: React.FC<BranchGraphToolbarProps> = ({
  model,
  showAllSwipes,
  zoom,
  onToggleAllEpisodes,
  onToggleShowAllSwipes,
  onZoomStep,
  onFitGraph,
  onCenterOnActive,
}) => (
  <div className="branch-graph-toolbar">
    <div className="branch-graph-toolbar-title">
      <GitBranch size={15} color="var(--accent-violet)" />
      <span>Branch Graph</span>
      <span className="branch-graph-stats">
        {model.totalTurnCount} {model.totalTurnCount === 1 ? "turn" : "turns"}
        {model.collapsedEpisodeCount > 0 &&
          ` (${model.collapsedEpisodeCount} ${
            model.collapsedEpisodeCount === 1 ? "episode" : "episodes"
          } collapsed)`}{" "}
        · {model.branchTipCount} {model.branchTipCount === 1 ? "timeline" : "timelines"}
        {model.totalHiddenSwipes > 0 &&
          ` · ${model.totalHiddenSwipes} unfollowed ${
            model.totalHiddenSwipes === 1 ? "swipe" : "swipes"
          }`}
      </span>
    </div>
    <div className="branch-graph-toolbar-actions">
      {model.episodes.length > 0 && (
        <button
          type="button"
          className={`btn btn-ghost branch-graph-tool-btn ${
            model.collapsedEpisodeCount === 0 ? "active" : ""
          }`}
          onClick={onToggleAllEpisodes}
          title={
            model.collapsedEpisodeCount > 0
              ? "Expand all summarized episodes into individual turns"
              : "Collapse all summarized episodes into summary nodes"
          }
        >
          {model.collapsedEpisodeCount > 0 ? (
            <ScrollText size={13} />
          ) : (
            <Minimize2 size={13} />
          )}
          <span>
            {model.collapsedEpisodeCount > 0 ? "Expand episodes" : "Collapse episodes"}
          </span>
        </button>
      )}
      {model.totalHiddenSwipes > 0 && (
        <button
          type="button"
          className={`btn btn-ghost branch-graph-tool-btn ${
            showAllSwipes ? "active" : ""
          }`}
          onClick={onToggleShowAllSwipes}
          title={
            showAllSwipes
              ? "Hide unfollowed swipes to declutter graph"
              : "Show all unfollowed swipes across the graph"
          }
        >
          {showAllSwipes ? <EyeOff size={13} /> : <Eye size={13} />}
          <span>
            {showAllSwipes ? "Hide swipes" : `Show swipes (${model.totalHiddenSwipes})`}
          </span>
        </button>
      )}
      <div className="branch-graph-zoom-group">
        <button
          type="button"
          className="btn btn-ghost branch-graph-icon-btn"
          onClick={() => onZoomStep(zoom * 0.85)}
          disabled={zoom <= MIN_GRAPH_ZOOM + 0.01}
          title="Zoom out"
          aria-label="Zoom out"
        >
          <ZoomOut size={14} />
        </button>
        <span className="branch-graph-zoom-pct">{Math.round(zoom * 100)}%</span>
        <button
          type="button"
          className="btn btn-ghost branch-graph-icon-btn"
          onClick={() => onZoomStep(zoom * 1.18)}
          disabled={zoom >= MAX_GRAPH_ZOOM - 0.01}
          title="Zoom in"
          aria-label="Zoom in"
        >
          <ZoomIn size={14} />
        </button>
      </div>
      <button
        type="button"
        className="btn btn-ghost branch-graph-tool-btn"
        onClick={onFitGraph}
        title="Fit entire branch graph into view"
      >
        <Maximize2 size={13} />
        <span>Fit</span>
      </button>
      <button
        type="button"
        className="btn btn-ghost branch-graph-tool-btn"
        onClick={onCenterOnActive}
        title="Center on active turn"
      >
        <Crosshair size={13} />
        <span>Active</span>
      </button>
    </div>
  </div>
);

export interface BranchGraphDetailBarProps {
  selectedNode: BranchGraphNode | null;
  campaign?: CampaignRecord;
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  selectedEpisodeGroup: EpisodeGroupMeta | null;
  selectedEpisodeVariantInfo: { index: number; variant: EpisodeSummaryVariant } | null;
  isMutatingLocked: boolean;
  isSwitching: boolean;
  isDeleting?: boolean;
  showAllSwipes: boolean;
  expandedAnchors: Set<string>;
  onStepEpisodeVariant: (episodeId: string, delta: number) => void;
  onToggleEpisodeExpanded: (episodeId: string, expand: boolean) => void;
  onSwitchTimeline: (tipTurnId: string) => void;
  onZoomToTurn: (turnId: string) => void;
  onBranchFromTurn: (turnId: string) => void;
  onToggleExpandedAnchor: (anchorId: string) => void;
  onRequestDelete?: (node: BranchGraphNode) => void;
}

export const BranchGraphDetailBar: React.FC<BranchGraphDetailBarProps> = ({
  selectedNode,
  campaign,
  characterRecords,
  selectedEpisodeGroup,
  selectedEpisodeVariantInfo,
  isMutatingLocked,
  isSwitching,
  isDeleting = false,
  showAllSwipes,
  expandedAnchors,
  onStepEpisodeVariant,
  onToggleEpisodeExpanded,
  onSwitchTimeline,
  onZoomToTurn,
  onBranchFromTurn,
  onToggleExpandedAnchor,
  onRequestDelete,
}) => {
  if (!selectedNode) return null;

  if (selectedEpisodeGroup && selectedEpisodeVariantInfo) {
    return (
      <div
        className="branch-graph-detail-bar"
        data-selected-episode-id={selectedEpisodeGroup.id}
      >
        <div className="branch-graph-detail-info">
          <div className="branch-graph-detail-head">
            <strong className="branch-graph-detail-turn">
              Episode {selectedEpisodeGroup.episodeIndex} ·{" "}
              {formatEpisodeRange(selectedEpisodeGroup)}
            </strong>
            <span
              className={`branch-graph-status-pill ${
                selectedNode.isActiveLeaf
                  ? "status-active-leaf"
                  : selectedEpisodeVariantInfo.variant.kind === "in_progress"
                  ? "status-in-progress"
                  : selectedEpisodeVariantInfo.variant.kind === "alternate"
                  ? "status-tip"
                  : "status-episode"
              }`}
            >
              {selectedNode.isActiveLeaf
                ? "Contains Active Tip"
                : selectedEpisodeVariantInfo.variant.kind === "in_progress"
                ? "Episode in Progress"
                : selectedEpisodeVariantInfo.variant.kind === "alternate"
                ? "Alternate Timeline Summary"
                : "Summarized Episode"}
            </span>
            <span className="branch-graph-detail-meta">
              {selectedEpisodeGroup.narrativeTurnCount}{" "}
              {selectedEpisodeGroup.narrativeTurnCount === 1 ? "turn" : "turns"}
              {selectedEpisodeGroup.waypointCount > 0 &&
                ` + ${selectedEpisodeGroup.waypointCount} map ${
                  selectedEpisodeGroup.waypointCount === 1 ? "move" : "moves"
                }`}
            </span>
            {selectedEpisodeGroup.outgoingBranchCount > 1 && (
              <span className="branch-graph-detail-meta">
                <GitBranch size={11} />
                {selectedEpisodeGroup.outgoingBranchCount} outgoing timelines
              </span>
            )}
            {selectedEpisodeGroup.hiddenSwipeCount > 0 && (
              <span className="branch-graph-detail-meta">
                <Layers size={11} />
                {selectedEpisodeGroup.hiddenSwipeCount} unfollowed{" "}
                {selectedEpisodeGroup.hiddenSwipeCount === 1 ? "swipe" : "swipes"} inside
              </span>
            )}
            {selectedEpisodeGroup.bookmarkCount > 0 && (
              <span className="ui-pill ui-pill--xs ui-pill--purple">
                <Bookmark size={11} fill="currentColor" />
                {selectedEpisodeGroup.bookmarkCount} bookmarked
              </span>
            )}
          </div>

          {selectedEpisodeGroup.summaryVariants.length > 1 && (
            <div className="branch-graph-variant-switcher">
              <button
                type="button"
                className="btn btn-ghost branch-graph-icon-btn"
                onClick={() => onStepEpisodeVariant(selectedEpisodeGroup.id, -1)}
                aria-label="View previous timeline summary"
                title="View previous timeline summary"
              >
                <ChevronLeft size={13} />
              </button>
              <span className="branch-graph-variant-label">
                {selectedEpisodeVariantInfo.variant.kind === "in_progress"
                  ? `Active timeline: Episode in Progress (${
                      selectedEpisodeGroup.summaryVariants.length - 1
                    } alternate ${
                      selectedEpisodeGroup.summaryVariants.length - 1 === 1
                        ? "summary"
                        : "summaries"
                    } available)`
                  : selectedEpisodeVariantInfo.variant.kind === "active"
                  ? `Active Timeline Summary (1 / ${selectedEpisodeGroup.summaryVariants.length})`
                  : `${
                      selectedEpisodeVariantInfo.variant.sourceLabel ?? "Alternate timeline"
                    } (${selectedEpisodeVariantInfo.index + 1} / ${
                      selectedEpisodeGroup.summaryVariants.length
                    })`}
              </span>
              <button
                type="button"
                className="btn btn-ghost branch-graph-icon-btn"
                onClick={() => onStepEpisodeVariant(selectedEpisodeGroup.id, 1)}
                aria-label="View alternate timeline summary"
                title="View alternate timeline summary"
              >
                <ChevronRight size={13} />
              </button>
            </div>
          )}

          <div className="branch-graph-detail-summary">
            {selectedEpisodeVariantInfo.variant.title}
          </div>

          {selectedEpisodeVariantInfo.variant.summaryText && (
            <div className="branch-graph-detail-prose">
              {selectedEpisodeVariantInfo.variant.summaryText}
            </div>
          )}
        </div>

        <div className="branch-graph-detail-actions">
          <button
            type="button"
            className="btn btn-cyan"
            onClick={() => onToggleEpisodeExpanded(selectedEpisodeGroup.id, true)}
            title="Expand this episode to inspect individual turns, zoom, or branch"
          >
            <ScrollText size={13} />
            <span>
              Expand {selectedEpisodeGroup.turnIds.length}{" "}
              {selectedEpisodeGroup.turnIds.length === 1 ? "turn" : "turns"}
            </span>
          </button>

          {!selectedNode.isActiveBranch &&
            selectedNode.uniqueDescendantTipId !== null && (
              <button
                type="button"
                className="btn btn-amber"
                disabled={isMutatingLocked || isSwitching}
                onClick={() => onSwitchTimeline(selectedNode.uniqueDescendantTipId!)}
                title="Load this alternate timeline and continue from its latest turn"
              >
                <GitBranch size={13} />
                <span>Switch to this timeline</span>
              </button>
            )}
        </div>
      </div>
    );
  }

  return (
    <div className="branch-graph-detail-bar" data-selected-turn-id={selectedNode.id}>
      <div className="branch-graph-detail-info">
        <div className="branch-graph-detail-head">
          <strong className="branch-graph-detail-turn">
            Turn #{selectedNode.depth}
          </strong>
          <span
            className={`branch-graph-status-pill ${
              selectedNode.isActiveLeaf
                ? "status-active-leaf"
                : selectedNode.isActiveBranch
                ? "status-active"
                : selectedNode.isExpandedSwipe
                ? "status-swipe"
                : selectedNode.isBranchTip
                ? "status-tip"
                : "status-alt"
            }`}
          >
            {selectedNode.isActiveLeaf
              ? "Active Tip"
              : selectedNode.isActiveBranch
              ? "On Active Timeline"
              : selectedNode.isExpandedSwipe
              ? "Unfollowed Swipe"
              : selectedNode.isBranchTip
              ? "Alternate Tip"
              : "Alternate Branch"}
          </span>
          <span className="branch-graph-detail-meta">
            <MapPin size={11} />
            {selectedNode.locationName}
          </span>
          <span className="branch-graph-detail-meta">
            {getTurnWorldTimestamp(selectedNode.turn)}
          </span>
          {selectedNode.episodicChunkLabel && (
            <span className="ui-pill ui-pill--xs ui-pill--amber">
              <Sparkles size={10} />
              Summary: {selectedNode.episodicChunkLabel}
            </span>
          )}
          {(() => {
            const povBadge = resolvePovActorBadge({
              povActorId: selectedNode.turn.pov_actor_id,
              campaign,
              characterRecords,
            });
            if (!povBadge) return null;
            return (
              <span
                className="ui-pill ui-pill--xs"
                style={{
                  color: povBadge.color,
                  background: povBadge.bgColor,
                  borderColor: povBadge.borderColor,
                }}
              >
                POV: {povBadge.label}
              </span>
            );
          })()}
          {selectedNode.isBookmarked && (
            <span className="ui-pill ui-pill--xs ui-pill--purple">
              <Bookmark size={10} fill="currentColor" />
              Bookmarked
            </span>
          )}
        </div>

        {getTurnNotableSummary(selectedNode.turn) && (
          <div className="branch-graph-detail-summary">
            ★ {getTurnNotableSummary(selectedNode.turn)}
          </div>
        )}

        {selectedNode.hasUserNote && selectedNode.turn.user_note?.trim() && (
          <div className="branch-graph-detail-bookmark-note">
            <Bookmark size={12} fill="currentColor" style={{ flexShrink: 0 }} />
            <span>{selectedNode.turn.user_note.trim()}</span>
          </div>
        )}

        <div className="branch-graph-detail-prompt">
          {selectedNode.kind === "opening" ? (
            <span>Opening Scene</span>
          ) : selectedNode.kind === "waypoint" ? (
            <span>
              <Compass size={11} style={{ verticalAlign: "-1px", marginRight: 4 }} />
              {selectedNode.turn.actor_id === "__fast_travel__" ? "Fast Move to " : "Map Move to "}
              {selectedNode.locationName}
            </span>
          ) : (
            <span>
              <strong>Prompt:</strong>{" "}
              {truncateInline(getTurnUserPreview(selectedNode.turn) || "[Narrator Turn]", 180)}
            </span>
          )}
        </div>

        {getTurnProsePreview(selectedNode.turn) && (
          <div className="branch-graph-detail-prose">
            {truncateInline(getTurnProsePreview(selectedNode.turn), 210)}
          </div>
        )}
      </div>

      <div className="branch-graph-detail-actions">
        {/* Zoom to moment: ONLY shown on the currently active timeline */}
        {selectedNode.isActiveBranch && (
          <button
            type="button"
            className="btn btn-cyan"
            onClick={() => onZoomToTurn(selectedNode.id)}
            title="Close modal and scroll chat to this turn"
          >
            <Navigation size={13} />
            <span>Zoom to moment</span>
          </button>
        )}

        {/* Switch to this timeline: ONLY on alternate branch tips or interior alternate nodes with a single unique tip */}
        {!selectedNode.isActiveBranch &&
          selectedNode.uniqueDescendantTipId !== null && (
            <button
              type="button"
              className="btn btn-amber"
              disabled={isMutatingLocked || isSwitching}
              onClick={() => onSwitchTimeline(selectedNode.uniqueDescendantTipId!)}
              title="Load this alternate timeline and continue from its latest turn"
            >
              <GitBranch size={13} />
              <span>Switch to this timeline</span>
            </button>
          )}

        {/* Branch from here: always available on any interior (non-leaf) node */}
        {!selectedNode.isBranchTip && !selectedNode.isExpandedSwipe && (
          <button
            type="button"
            className="btn"
            disabled={isMutatingLocked || isSwitching}
            onClick={() => onBranchFromTurn(selectedNode.id)}
            title={`Rewind to Turn #${selectedNode.depth} and start a new branch from here`}
          >
            <GitBranch size={13} />
            <span>Branch from here</span>
          </button>
        )}

        {/* Collapse parent episode when viewing an expanded member turn */}
        {selectedNode.memberEpisodeId && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => onToggleEpisodeExpanded(selectedNode.memberEpisodeId!, false)}
            title="Collapse this summarized episode back into a summary node"
          >
            <Minimize2 size={13} />
            <span>Collapse Episode</span>
          </button>
        )}

        {/* Per-node unfollowed swipe toggle */}
        {selectedNode.hiddenSwipes.length > 0 && (
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => onToggleExpandedAnchor(selectedNode.id)}
          >
            <Layers size={13} />
            <span>
              {showAllSwipes || expandedAnchors.has(selectedNode.id)
                ? `Hide ${selectedNode.hiddenSwipes.length} ${
                    selectedNode.hiddenSwipes.length === 1 ? "swipe" : "swipes"
                  }`
                : `Show ${selectedNode.hiddenSwipes.length} unfollowed ${
                    selectedNode.hiddenSwipes.length === 1 ? "swipe" : "swipes"
                  }`}
            </span>
          </button>
        )}

        {/* Subtree / branch deletion trigger (non-root turn/waypoint/swipe nodes only) */}
        {onRequestDelete && isDeletableBranchGraphNode(selectedNode) && (
          <button
            type="button"
            className="btn btn-danger"
            data-branch-delete-btn="true"
            disabled={isMutatingLocked || isSwitching || isDeleting}
            onClick={() => onRequestDelete(selectedNode)}
            title={
              selectedNode.isExpandedSwipe
                ? `Delete this unfollowed swipe from Turn #${selectedNode.depth}`
                : `Delete Turn #${selectedNode.depth} and its descendants…`
            }
          >
            <Trash2 size={13} />
            <span>Delete…</span>
          </button>
        )}
      </div>
    </div>
  );
};
