import React from "react";
import type { CampaignStateBundle, TurnSubtreeDeleteOptions } from "../../types";
import { BranchGraphDeleteModal } from "./branchGraph/BranchGraphDeleteModal";
import {
  BranchGraphDetailBar,
  BranchGraphToolbar,
} from "./branchGraph/BranchGraphOverlays";
import { BranchGraphSvgStage } from "./branchGraph/BranchGraphSvgStage";
import { useBranchGraphDeleteState } from "./branchGraph/useBranchGraphDeleteState";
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
  onDeleteTurnSubtree?: (
    turnId: string,
    options?: Omit<TurnSubtreeDeleteOptions, "signal">
  ) => Promise<CampaignStateBundle | undefined | void> | void;
  onDeleteModalOpenChange?: (isOpen: boolean) => void;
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
  onDeleteTurnSubtree,
  onDeleteModalOpenChange,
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

  const del = useBranchGraphDeleteState({
    campaignId: bundle.campaign.id,
    activeLeafId: g.activeLeafId,
    model: g.model,
    selectedNode: g.selectedNode,
    stageRef: g.stageRef,
    isMutatingLocked,
    isSwitching: g.isSwitching,
    episodeExpandOverrides: g.episodeExpandOverrides,
    onSelectNodeId: g.setSelectedNodeId,
    onDeleteTurnSubtree,
    onDeleteModalOpenChange,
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
        campaign={bundle.campaign}
        characterRecords={bundle.character_records}
        pan={g.pan}
        zoom={g.zoom}
        isPanning={g.isPanning}
        effectiveSelectedId={g.effectiveSelectedId}
        selectedPath={g.selectedPath}
        deleteHighlightSets={del.deleteHighlightSets}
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
        campaign={bundle.campaign}
        characterRecords={bundle.character_records}
        selectedEpisodeGroup={selectedEpisodeGroup}
        selectedEpisodeVariantInfo={selectedEpisodeVariantInfo}
        isMutatingLocked={isMutatingLocked}
        isSwitching={g.isSwitching}
        isDeleting={del.isDeleting}
        showAllSwipes={g.showAllSwipes}
        expandedAnchors={g.expandedAnchors}
        onStepEpisodeVariant={g.stepEpisodeVariant}
        onToggleEpisodeExpanded={g.toggleEpisodeExpanded}
        onSwitchTimeline={(id) => void g.handleTriggerSwitchTimeline(id)}
        onZoomToTurn={onZoomToTurn}
        onBranchFromTurn={(id) => void g.handleTriggerBranchFrom(id)}
        onToggleExpandedAnchor={g.toggleExpandedAnchor}
        onRequestDelete={onDeleteTurnSubtree ? del.openDeleteModal : undefined}
      />

      <BranchGraphDeleteModal
        isOpen={Boolean(del.deleteTargetNode)}
        targetNode={del.deleteTargetNode}
        preview={del.deletePreview}
        isLoadingPreview={del.isLoadingPreview}
        previewError={del.previewError}
        deleteError={del.deleteError}
        scope={del.deleteScope}
        isDeleting={del.isDeleting}
        onScopeChange={del.handleScopeChange}
        onCancel={del.closeDeleteModal}
        onConfirm={() => void del.confirmDelete()}
      />
    </div>
  );
};
