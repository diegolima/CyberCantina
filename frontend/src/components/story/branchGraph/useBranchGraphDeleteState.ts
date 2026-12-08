import type React from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../../api";
import type {
  CampaignStateBundle,
  TurnDeletePreviewResponse,
  TurnDeleteScope,
  TurnSubtreeDeleteOptions,
} from "../../../types";
import type { BranchGraphModel, BranchGraphNode } from "../branchGraphLayout";
import {
  buildDeleteHighlightSets,
  EMPTY_DELETE_HIGHLIGHT_SETS,
  resolvePostDeleteSelectionId,
  shouldHandleBranchGraphDeleteKey,
} from "./branchGraphDeleteHelpers";

export interface UseBranchGraphDeleteStateOptions {
  campaignId: string;
  activeLeafId: string | null;
  model: BranchGraphModel;
  selectedNode: BranchGraphNode | null;
  stageRef?: React.RefObject<HTMLDivElement | null>;
  isMutatingLocked: boolean;
  isSwitching: boolean;
  episodeExpandOverrides: Record<string, boolean>;
  onSelectNodeId: (nodeId: string | null) => void;
  onDeleteTurnSubtree?: (
    turnId: string,
    options?: Omit<TurnSubtreeDeleteOptions, "signal">
  ) => Promise<CampaignStateBundle | undefined | void> | void;
  onDeleteModalOpenChange?: (isOpen: boolean) => void;
}

export function useBranchGraphDeleteState({
  campaignId,
  activeLeafId,
  model,
  selectedNode,
  stageRef,
  isMutatingLocked,
  isSwitching,
  episodeExpandOverrides,
  onSelectNodeId,
  onDeleteTurnSubtree,
  onDeleteModalOpenChange,
}: UseBranchGraphDeleteStateOptions) {
  const [deleteTargetNode, setDeleteTargetNode] = useState<BranchGraphNode | null>(null);
  const [deleteScope, setDeleteScope] = useState<TurnDeleteScope>("subtree");
  const [deletePreview, setDeletePreview] = useState<TurnDeletePreviewResponse | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const previewNonceRef = useRef(0);

  const openDeleteModal = useCallback((node: BranchGraphNode) => {
    setDeleteTargetNode(node);
    setDeleteScope("subtree");
    setDeletePreview(null);
    setPreviewError(null);
    setDeleteError(null);
  }, []);

  const closeDeleteModal = useCallback(() => {
    if (isDeleting) return;
    setDeleteTargetNode(null);
    setDeletePreview(null);
    setPreviewError(null);
    setDeleteError(null);
  }, [isDeleting]);

  const handleScopeChange = useCallback((nextScope: TurnDeleteScope) => {
    setDeleteScope(nextScope);
    setDeleteError(null);
  }, []);

  useEffect(() => {
    onDeleteModalOpenChange?.(Boolean(deleteTargetNode));
    return () => {
      onDeleteModalOpenChange?.(false);
    };
  }, [deleteTargetNode, onDeleteModalOpenChange]);

  useEffect(() => {
    if (!deleteTargetNode) {
      setDeletePreview(null);
      setIsLoadingPreview(false);
      setPreviewError(null);
      return;
    }

    const reqNonce = ++previewNonceRef.current;
    const ac = new AbortController();
    setIsLoadingPreview(true);
    setPreviewError(null);

    void api
      .previewTurnSubtreeDelete(campaignId, deleteTargetNode.id, {
        scope: deleteScope,
        include_anchored_swipes: !deleteTargetNode.isExpandedSwipe,
        signal: ac.signal,
      })
      .then((res) => {
        if (previewNonceRef.current !== reqNonce || ac.signal.aborted) return;
        setDeletePreview(res);
        setIsLoadingPreview(false);
      })
      .catch((err) => {
        if (previewNonceRef.current !== reqNonce || ac.signal.aborted) return;
        setDeletePreview(null);
        setPreviewError(
          err instanceof Error ? err.message : "Failed to inspect deletion impact."
        );
        setIsLoadingPreview(false);
      });

    return () => {
      ac.abort();
    };
  }, [campaignId, deleteScope, deleteTargetNode]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (
        !shouldHandleBranchGraphDeleteKey(event, {
          canDelete: Boolean(onDeleteTurnSubtree),
          isMutatingLocked,
          isSwitching,
          isDeleteModalOpen: Boolean(deleteTargetNode),
          selectedNode,
          stageElement: stageRef?.current ?? null,
        })
      ) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      if (selectedNode) {
        openDeleteModal(selectedNode);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [
    deleteTargetNode,
    isMutatingLocked,
    isSwitching,
    onDeleteTurnSubtree,
    openDeleteModal,
    selectedNode,
    stageRef,
  ]);

  const deleteHighlightSets = useMemo(() => {
    if (!deleteTargetNode || !deletePreview) {
      return EMPTY_DELETE_HIGHLIGHT_SETS;
    }
    return buildDeleteHighlightSets(model, deletePreview.deleted_turn_ids);
  }, [deletePreview, deleteTargetNode, model]);

  const confirmDelete = useCallback(async () => {
    if (
      !deleteTargetNode ||
      !deletePreview ||
      !deletePreview.can_delete ||
      !onDeleteTurnSubtree ||
      isDeleting
    ) {
      return;
    }
    setIsDeleting(true);
    setDeleteError(null);
    try {
      const updatedBundle = await onDeleteTurnSubtree(deleteTargetNode.id, {
        scope: deleteScope,
        include_anchored_swipes: !deleteTargetNode.isExpandedSwipe,
      });
      if (updatedBundle) {
        const nextActiveLeaf = updatedBundle.campaign.active_leaf_turn_id ?? null;
        const effectiveOverrides =
          nextActiveLeaf !== activeLeafId ? {} : episodeExpandOverrides;
        onSelectNodeId(
          resolvePostDeleteSelectionId(deletePreview, updatedBundle, effectiveOverrides)
        );
      } else {
        onSelectNodeId(deletePreview.surviving_parent_turn_id);
      }
      setDeleteTargetNode(null);
      setDeletePreview(null);
      setPreviewError(null);
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : "Failed to delete selected turns."
      );
    } finally {
      setIsDeleting(false);
    }
  }, [
    activeLeafId,
    deletePreview,
    deleteScope,
    deleteTargetNode,
    episodeExpandOverrides,
    isDeleting,
    onDeleteTurnSubtree,
    onSelectNodeId,
  ]);

  return {
    deleteTargetNode,
    deleteScope,
    deletePreview,
    isLoadingPreview,
    previewError,
    deleteError,
    isDeleting,
    deleteHighlightSets,
    openDeleteModal,
    closeDeleteModal,
    handleScopeChange,
    confirmDelete,
  };
}
