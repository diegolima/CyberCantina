import React, { useId, useRef } from "react";
import { AlertTriangle, Bookmark, GitBranch, Lock, Trash2, X } from "lucide-react";
import { useModalDialog } from "../../../hooks/useModalDialog";
import type { TurnDeletePreviewResponse, TurnDeleteScope } from "../../../types";
import type { BranchGraphNode } from "../branchGraphLayout";
import { truncateInline } from "./branchGraphTextHelpers";

export interface BranchGraphDeleteModalProps {
  isOpen: boolean;
  targetNode: BranchGraphNode | null;
  preview: TurnDeletePreviewResponse | null;
  isLoadingPreview: boolean;
  previewError: string | null;
  deleteError: string | null;
  scope: TurnDeleteScope;
  isDeleting: boolean;
  onScopeChange: (nextScope: TurnDeleteScope) => void;
  onCancel: () => void;
  onConfirm: () => void;
}

export const BranchGraphDeleteModal: React.FC<BranchGraphDeleteModalProps> = ({
  isOpen,
  targetNode,
  preview,
  isLoadingPreview,
  previewError,
  deleteError,
  scope,
  isDeleting,
  onScopeChange,
  onCancel,
  onConfirm,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();

  useModalDialog({
    isOpen,
    onClose: onCancel,
    disableEscape: isDeleting,
    dialogRef,
  });

  if (!isOpen || !targetNode) return null;

  const isBlocked = Boolean(preview && preview.blocking_chapters.length > 0);
  const previewMatchesScope =
    Boolean(preview) && (!preview!.can_prune_whole_branch || preview!.scope === scope);
  const canConfirm =
    Boolean(preview) &&
    preview!.can_delete &&
    previewMatchesScope &&
    !isLoadingPreview &&
    !previewError &&
    !isDeleting;
  const totalCount = preview?.total_turn_count ?? 1;
  const effectiveDepth = preview?.effective_root_depth ?? targetNode.depth;

  const headerTitle = targetNode.isExpandedSwipe
    ? `Delete Unfollowed Swipe (Turn #${targetNode.depth})`
    : preview?.scope === "branch" && preview.can_prune_whole_branch
    ? `Prune Alternate Branch from Turn #${effectiveDepth}`
    : preview && preview.visible_turn_count > 1
    ? `Delete Subtree from Turn #${effectiveDepth}`
    : `Delete Turn #${targetNode.depth}`;

  const artifactItems: string[] = [];
  if (preview) {
    if (preview.major_event_count > 0) {
      artifactItems.push(
        `${preview.major_event_count} Major ${
          preview.major_event_count === 1 ? "Event" : "Events"
        }`
      );
    }
    if (preview.improvised_location_count > 0) {
      artifactItems.push(
        `${preview.improvised_location_count} improvised ${
          preview.improvised_location_count === 1 ? "location" : "locations"
        }`
      );
    }
    if (preview.improvised_lore_count > 0) {
      artifactItems.push(
        `${preview.improvised_lore_count} improvised ${
          preview.improvised_lore_count === 1 ? "lore entry" : "lore entries"
        }`
      );
    }
    if (preview.episodic_chunk_count > 0) {
      artifactItems.push(
        `${preview.episodic_chunk_count} episodic ${
          preview.episodic_chunk_count === 1 ? "summary" : "summaries"
        }`
      );
    }
    if (preview.gm_message_count > 0) {
      artifactItems.push(
        `${preview.gm_message_count} GM Talk ${
          preview.gm_message_count === 1 ? "message" : "messages"
        }`
      );
    }
  }

  return (
    <div
      className="modal-backdrop branch-graph-delete-backdrop"
      onClick={(e) => {
        e.stopPropagation();
        if (!isDeleting) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel branch-graph-delete-panel"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <span id={titleId} className="branch-graph-delete-title">
            <AlertTriangle size={17} />
            <span>{headerTitle}</span>
          </span>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={onCancel}
            disabled={isDeleting}
            aria-label="Cancel deletion"
            style={{ padding: "4px 6px" }}
          >
            <X size={15} />
          </button>
        </div>

        <div className="modal-body branch-graph-delete-body">
          {preview?.can_prune_whole_branch && (
            <div
              className="branch-graph-delete-scope-group"
              role="radiogroup"
              aria-label="Deletion scope"
            >
              <label
                className={`branch-graph-delete-scope-option ${
                  scope === "subtree" ? "is-selected" : ""
                }`}
              >
                <input
                  type="radio"
                  name="branch-graph-delete-scope"
                  value="subtree"
                  checked={scope === "subtree"}
                  disabled={isDeleting}
                  onChange={() => onScopeChange("subtree")}
                />
                <span>
                  <strong>Delete from Turn #{targetNode.depth} onward</strong>
                  <small>Keeps earlier turns on this alternate branch intact.</small>
                </span>
              </label>
              <label
                className={`branch-graph-delete-scope-option ${
                  scope === "branch" ? "is-selected" : ""
                }`}
              >
                <input
                  type="radio"
                  name="branch-graph-delete-scope"
                  value="branch"
                  checked={scope === "branch"}
                  disabled={isDeleting}
                  onChange={() => onScopeChange("branch")}
                />
                <span>
                  <strong>
                    Prune entire alternate branch back to fork (from Turn #
                    {preview.prune_branch_root_depth ?? targetNode.depth})
                  </strong>
                  <small>
                    Removes the whole alternate branch starting at its first divergent turn.
                  </small>
                </span>
              </label>
            </div>
          )}

          {isLoadingPreview && !preview && (
            <div className="branch-graph-delete-loading">
              Calculating blast radius across timelines…
            </div>
          )}

          {previewError && (
            <div className="branch-graph-delete-callout branch-graph-delete-callout--danger">
              {previewError}
            </div>
          )}

          {preview && (
            <>
              <div className="branch-graph-delete-impact-card">
                <div className="branch-graph-delete-impact-summary">
                  This permanently deletes{" "}
                  <strong>
                    {preview.total_turn_count}{" "}
                    {preview.total_turn_count === 1 ? "turn" : "turns"}
                  </strong>
                  {preview.hidden_swipe_count > 0 && (
                    <span>
                      {" "}
                      ({preview.visible_turn_count} visible +{" "}
                      {preview.hidden_swipe_count} unfollowed{" "}
                      {preview.hidden_swipe_count === 1 ? "swipe" : "swipes"})
                    </span>
                  )}
                  {preview.removed_tip_count > 0 && (
                    <span>
                      {" "}
                      across{" "}
                      <strong>
                        {preview.removed_tip_count}{" "}
                        {preview.removed_tip_count === 1 ? "timeline" : "timelines"}
                      </strong>
                    </span>
                  )}
                  .
                </div>
                <div className="branch-graph-delete-impact-pills">
                  {preview.active_branch_turn_count > 0 && (
                    <span className="ui-pill ui-pill--xs ui-pill--amber">
                      {preview.active_branch_turn_count} on active timeline
                    </span>
                  )}
                  {preview.alternate_branch_turn_count > 0 && (
                    <span className="ui-pill ui-pill--xs ui-pill--violet">
                      {preview.alternate_branch_turn_count} on alternate branch
                    </span>
                  )}
                  {artifactItems.map((item) => (
                    <span key={item} className="ui-pill ui-pill--xs">
                      {item}
                    </span>
                  ))}
                </div>
              </div>

              {preview.affects_active_timeline && (
                <div className="branch-graph-delete-callout branch-graph-delete-callout--amber">
                  <GitBranch size={14} style={{ flexShrink: 0, marginTop: 2 }} />
                  <span>
                    <strong>Active timeline rollback:</strong> Continuing this deletion
                    will roll your active story back to{" "}
                    <strong>Turn #{preview.rollback_target_depth ?? 0}</strong>.
                  </span>
                </div>
              )}

              {preview.bookmarked_turns.length > 0 && (
                <div className="branch-graph-delete-callout branch-graph-delete-callout--purple">
                  <Bookmark
                    size={14}
                    fill="currentColor"
                    style={{ flexShrink: 0, marginTop: 2 }}
                  />
                  <div>
                    <div>
                      <strong>
                        {preview.bookmarked_turns.length} bookmarked{" "}
                        {preview.bookmarked_turns.length === 1 ? "turn" : "turns"} will
                        be deleted:
                      </strong>
                    </div>
                    <ul className="branch-graph-delete-list">
                      {preview.bookmarked_turns.slice(0, 5).map((bm) => (
                        <li key={bm.turn_id}>
                          <strong>Turn #{bm.depth_index}</strong>
                          {bm.user_note
                            ? ` — "${truncateInline(bm.user_note, 90)}"`
                            : bm.notable_event_summary
                            ? ` — ${truncateInline(bm.notable_event_summary, 90)}`
                            : ""}
                        </li>
                      ))}
                      {preview.bookmarked_turns.length > 5 && (
                        <li>+{preview.bookmarked_turns.length - 5} more bookmarked turns</li>
                      )}
                    </ul>
                  </div>
                </div>
              )}

              {isBlocked && (
                <div className="branch-graph-delete-callout branch-graph-delete-callout--danger">
                  <Lock size={14} style={{ flexShrink: 0, marginTop: 2 }} />
                  <div>
                    <div>
                      <strong>Blocked by closed Campaign Chapters:</strong> Reopen or
                      delete these chapters in the <em>Chapters</em> tab before deleting
                      their turns:
                    </div>
                    <ul className="branch-graph-delete-list">
                      {preview.blocking_chapters.map((ch) => (
                        <li key={ch.chapter_id}>
                          <strong>{ch.title}</strong> (Turns {ch.start_turn_depth}–
                          {ch.end_turn_depth} ·{" "}
                          {ch.is_on_active_timeline
                            ? "Active Timeline"
                            : "Alternate Branch"}
                          {ch.user_edited ? " · Edited" : ""})
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}
            </>
          )}

          {deleteError && (
            <div className="branch-graph-delete-callout branch-graph-delete-callout--danger">
              {deleteError}
            </div>
          )}

          <div className="branch-graph-delete-footer">
            <button
              type="button"
              className="btn"
              onClick={onCancel}
              disabled={isDeleting}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={onConfirm}
              disabled={!canConfirm}
              data-branch-delete-confirm="true"
            >
              <Trash2 size={13} />
              <span>
                {isDeleting
                  ? "Deleting…"
                  : `Delete ${totalCount} ${totalCount === 1 ? "turn" : "turns"}`}
              </span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
