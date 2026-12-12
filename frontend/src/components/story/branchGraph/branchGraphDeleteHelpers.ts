import type {
  CampaignStateBundle,
  TurnDeletePreviewResponse,
} from "../../../types";
import { getActiveBranchTreeNodes, getTurnTreeNodes } from "../../../utils/turnTree";
import {
  buildBranchGraphModel,
  findContainingEpisodeId,
  type BranchGraphModel,
  type BranchGraphNode,
} from "../branchGraphLayout";

export interface BranchDeleteHighlightSets {
  nodeIds: Set<string>;
  episodeIds: Set<string>;
  edgeIds: Set<string>;
}

export const EMPTY_DELETE_HIGHLIGHT_SETS: BranchDeleteHighlightSets = {
  nodeIds: new Set<string>(),
  episodeIds: new Set<string>(),
  edgeIds: new Set<string>(),
};

/**
 * Only concrete non-root turn/waypoint/swipe nodes (depth > 0, not collapsed episodes)
 * may initiate deletion in the Branch Graph.
 */
export function isDeletableBranchGraphNode(
  node: BranchGraphNode | null | undefined
): boolean {
  return Boolean(node && node.kind !== "episode" && node.depth > 0);
}

/**
 * Guard Delete/Backspace shortcuts so they never fire while typing in form controls,
 * holding modifier keys, mutating, or when the delete modal is already open.
 */
export function shouldHandleBranchGraphDeleteKey(
  event: Pick<
    KeyboardEvent,
    "key" | "metaKey" | "ctrlKey" | "altKey" | "shiftKey" | "defaultPrevented" | "target"
  >,
  opts: {
    canDelete: boolean;
    isMutatingLocked: boolean;
    isSwitching: boolean;
    isDeleteModalOpen: boolean;
    selectedNode: BranchGraphNode | null;
    stageElement?: Element | null;
  }
): boolean {
  if (!opts.canDelete || opts.isMutatingLocked || opts.isSwitching || opts.isDeleteModalOpen) {
    return false;
  }
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) {
    return false;
  }
  if (event.key !== "Delete" && event.key !== "Backspace") {
    return false;
  }
  if (!isDeletableBranchGraphNode(opts.selectedNode)) {
    return false;
  }
  const target = event.target as {
    tagName?: string;
    isContentEditable?: boolean;
    closest?: (selector: string) => unknown;
  } | null;
  if (target) {
    const tag = (target.tagName ?? "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") {
      return false;
    }
    if (target.isContentEditable) {
      return false;
    }
    if (
      typeof target.closest === "function" &&
      target.closest('input, textarea, select, [contenteditable="true"], [contenteditable=""]')
    ) {
      return false;
    }
    const closestDialog =
      typeof target.closest === "function"
        ? (target.closest('[role="dialog"]') as { contains?: (el: unknown) => boolean } | null)
        : null;
    if (
      closestDialog &&
      (!opts.stageElement ||
        typeof closestDialog.contains !== "function" ||
        !closestDialog.contains(opts.stageElement))
    ) {
      return false;
    }
  }
  return true;
}

/**
 * Compute SVG highlight sets for nodes, collapsed episodes, and edges.
 * Edges are highlighted strictly by `toId` (never `fromId`) so surviving branches
 * exiting a partially-deleted collapsed episode are never painted red.
 */
export function buildDeleteHighlightSets(
  model: BranchGraphModel,
  deletedTurnIds: readonly string[]
): BranchDeleteHighlightSets {
  if (!deletedTurnIds || deletedTurnIds.length === 0) {
    return {
      nodeIds: new Set<string>(),
      episodeIds: new Set<string>(),
      edgeIds: new Set<string>(),
    };
  }
  const deletedSet = new Set(deletedTurnIds);
  const nodeIds = new Set<string>();
  const episodeIds = new Set<string>();

  for (const node of model.nodes) {
    if (node.kind === "episode") {
      if (node.episodeGroup?.turnIds.some((tid) => deletedSet.has(tid))) {
        episodeIds.add(node.id);
      }
    } else if (deletedSet.has(node.id)) {
      nodeIds.add(node.id);
    }
  }

  const highlightedVisualIds = new Set<string>([...nodeIds, ...episodeIds]);
  const edgeIds = new Set<string>();
  for (const edge of model.edges) {
    if (highlightedVisualIds.has(edge.toId)) {
      edgeIds.add(edge.id);
    }
  }

  return { nodeIds, episodeIds, edgeIds };
}

/**
 * Re-anchor selection on the surviving parent turn after deletion, resolving to its
 * containing collapsed episode if the parent is hidden inside a collapsed episode.
 */
export function resolvePostDeleteSelectionId(
  preview: Pick<TurnDeletePreviewResponse, "surviving_parent_turn_id">,
  updatedBundle: CampaignStateBundle,
  episodeExpandOverrides: Record<string, boolean>
): string | null {
  const parentId = preview.surviving_parent_turn_id;
  const activeLeafId =
    updatedBundle.campaign.active_leaf_turn_id ??
    updatedBundle.active_branch_turns[updatedBundle.active_branch_turns.length - 1]?.id ??
    null;

  const nextModel = buildBranchGraphModel({
    allTurns: getTurnTreeNodes(updatedBundle),
    activeBranchTurns: getActiveBranchTreeNodes(updatedBundle),
    activeLeafId,
    episodicChunks: updatedBundle.episodic_chunks,
    allEpisodicChunks: updatedBundle.all_episodic_chunks,
    episodeExpandOverrides,
  });

  if (parentId && nextModel.nodeById[parentId]) {
    return parentId;
  }
  if (parentId) {
    const epId = findContainingEpisodeId(
      {
        allTurns: getTurnTreeNodes(updatedBundle),
        activeBranchTurns: getActiveBranchTreeNodes(updatedBundle),
        activeLeafId,
        episodicChunks: updatedBundle.episodic_chunks,
        allEpisodicChunks: updatedBundle.all_episodic_chunks,
      },
      parentId
    );
    if (epId && nextModel.nodeById[epId]) {
      return epId;
    }
  }
  return activeLeafId;
}
