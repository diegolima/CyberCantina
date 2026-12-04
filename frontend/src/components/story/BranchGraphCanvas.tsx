import React from "react";
import type { CampaignStateBundle } from "../../types";
import {
  BranchGraphDetailBar,
  BranchGraphToolbar,
} from "./branchGraph/BranchGraphOverlays";
import { BranchGraphSvgStage } from "./branchGraph/BranchGraphSvgStage";
import { useBranchGraphViewport } from "./branchGraph/useBranchGraphViewport";

export interface BranchGraphCanvasProps {
  bundle: CampaignStateBundle;
  isMutatingLocked?: boolean;
  /** Optional initial selected node ID (defaults to active leaf; useful for SSR tests). */
  initialSelectedNodeId?: string | null;
  /** Optional initial episode expand/collapse overrides (helpful in SSR tests). */
  initialEpisodeExpandOverrides?: Record<string, boolean>;
  /** When true, center the initial viewport directly on `initialSelectedNodeId`. */
  focusSelectedOnMount?: boolean;
  onZoomToTurn: (turnId: string) => void;
  onSwitchTimeline: (tipTurnId: string) => Promise<void> | void;
  onBranchFromTurn: (turnId: string) => Promise<void> | void;
}

export const BranchGraphCanvas: React.FC<BranchGraphCanvasProps> = ({
  bundle,
  isMutatingLocked = false,
  initialSelectedNodeId,
  initialEpisodeExpandOverrides,
  focusSelectedOnMount = false,
  onZoomToTurn,
  onSwitchTimeline,
  onBranchFromTurn,
}) => {
  const g = useBranchGraphViewport({
    bundle,
    isMutatingLocked,
    initialSelectedNodeId,
    initialEpisodeExpandOverrides,
    focusSelectedOnMount,
    onSwitchTimeline,
    onBranchFromTurn,
  });

  if (g.model.nodes.length === 0) {
    return (
      <div className="ui-empty-state ui-empty-state--fill">
        No turns in this campaign yet.
      </div>
    );
  }

  const selectedEpisodeGroup =
    g.selectedNode?.kind === "episode" ? g.selectedNode.episodeGroup : null;
  const selectedEpisodeVariantInfo = selectedEpisodeGroup
    ? g.getActiveVariant(selectedEpisodeGroup)
    : null;

  return (
    <div className="branch-graph-shell">
      {/* Screen-space Header & Pan/Zoom Toolbar (outside <svg>) */}
      <BranchGraphToolbar
        model={g.model}
        showAllSwipes={g.showAllSwipes}
        zoom={g.zoom}
        onToggleAllEpisodes={g.handleToggleAllEpisodes}
        onToggleShowAllSwipes={() => g.setShowAllSwipes((v) => !v)}
        onZoomStep={(nextZoom) => g.applyZoomAroundPoint(nextZoom)}
        onFitGraph={g.handleFitGraph}
        onCenterOnActive={g.handleCenterOnActive}
      />

      {/* Pan/Zoom SVG Tree Stage */}
      <BranchGraphSvgStage
        stageRef={g.stageRef}
        model={g.model}
        pan={g.pan}
        zoom={g.zoom}
        isPanning={g.isPanning}
        effectiveSelectedId={g.effectiveSelectedId}
        selectedPath={g.selectedPath}
        expandedAnchors={g.expandedAnchors}
        showAllSwipes={g.showAllSwipes}
        isMutatingLocked={isMutatingLocked}
        getActiveVariant={g.getActiveVariant}
        onWheel={g.handleWheel}
        onPointerDown={g.handlePointerDown}
        onPointerMove={g.handlePointerMove}
        onPointerUp={g.handlePointerUp}
        onSelectNode={g.setSelectedNodeId}
        onToggleEpisodeExpanded={g.toggleEpisodeExpanded}
        onStepEpisodeVariant={g.stepEpisodeVariant}
        onToggleExpandedAnchor={g.toggleExpandedAnchor}
        onSwitchTimeline={(id) => void g.handleTriggerSwitchTimeline(id)}
      />

      {/* Screen-Space HTML Node Detail & Action Bar (outside <svg>) */}
      <BranchGraphDetailBar
        selectedNode={g.selectedNode}
        selectedEpisodeGroup={selectedEpisodeGroup}
        selectedEpisodeVariantInfo={selectedEpisodeVariantInfo}
        isMutatingLocked={isMutatingLocked}
        isSwitching={g.isSwitching}
        showAllSwipes={g.showAllSwipes}
        expandedAnchors={g.expandedAnchors}
        onStepEpisodeVariant={g.stepEpisodeVariant}
        onToggleEpisodeExpanded={g.toggleEpisodeExpanded}
        onSwitchTimeline={(id) => void g.handleTriggerSwitchTimeline(id)}
        onZoomToTurn={onZoomToTurn}
        onBranchFromTurn={(id) => void g.handleTriggerBranchFrom(id)}
        onToggleExpandedAnchor={g.toggleExpandedAnchor}
      />
    </div>
  );
};
