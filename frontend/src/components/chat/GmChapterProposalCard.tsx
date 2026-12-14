import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCheck,
  ChevronDown,
  Loader2,
  Pencil,
  RotateCcw,
  X,
} from "lucide-react";
import type { GmChapterChangeItem, GmChapterProposal } from "../../types";
import {
  buildChapterChangeDiffRows,
  validateChapterInlineEdit,
} from "../../utils/gmChapterDiff";

export interface GmChapterProposalCardProps {
  proposal: GmChapterProposal;
  isBusy?: boolean;
  error?: string | null;
  onConfirm: (
    selectedChangeIds: string[],
    editedValues: Record<string, string>
  ) => void;
  onCancel: () => void;
  onOpenChapter?: (chapterId: string) => void;
}

function getStatusPillText(proposal: GmChapterProposal): string {
  if (proposal.status === "pending") return "Pending Review";
  if (proposal.status === "cancelled") return "Dismissed";
  const appliedCount = proposal.changes.filter((c) => c.applied).length;
  if (proposal.changes.length > 1 && appliedCount < proposal.changes.length) {
    return `Applied (${appliedCount}/${proposal.changes.length})`;
  }
  return "Applied";
}

function getInlineCharLimit(field: GmChapterChangeItem["field"]): number | null {
  if (field === "title") return 120;
  if (field === "summary") return 280;
  return null;
}

export const GmChapterProposalCard: React.FC<GmChapterProposalCardProps> = ({
  proposal,
  isBusy = false,
  error = null,
  onConfirm,
  onCancel,
  onOpenChapter,
}) => {
  const isPending = proposal.status === "pending";
  const [selectedIds, setSelectedIds] = useState<string[]>(() =>
    proposal.changes.map((c) => c.change_id)
  );
  const [editedValues, setEditedValues] = useState<Record<string, string>>({});
  const [editingChangeId, setEditingChangeId] = useState<string | null>(null);
  const [isExpanded, setIsExpanded] = useState<boolean>(isPending);
  const proposalRef = useRef(proposal);
  proposalRef.current = proposal;

  useEffect(() => {
    setSelectedIds(proposalRef.current.changes.map((c) => c.change_id));
    setEditedValues({});
    setEditingChangeId(null);
    setIsExpanded(proposalRef.current.status === "pending");
  }, [proposal.id, proposal.status]);

  const showBody = isPending || isExpanded;
  const statusLabel = getStatusPillText(proposal);

  const validationErrors: Record<string, string> = {};
  for (const chg of proposal.changes) {
    if (!selectedIds.includes(chg.change_id)) continue;
    const effVal = editedValues[chg.change_id] ?? chg.after_text;
    const err = validateChapterInlineEdit(chg.field, effVal);
    if (err) {
      validationErrors[chg.change_id] = err;
    }
  }
  const hasValidationError = Object.keys(validationErrors).length > 0;

  const toggleId = (changeId: string) => {
    setSelectedIds((prev) =>
      prev.includes(changeId)
        ? prev.filter((id) => id !== changeId)
        : [...prev, changeId]
    );
  };

  return (
    <div
      className={`gm-codex-proposal-card gm-chapter-proposal-card gm-chapter-proposal-card--${proposal.status}`}
      data-chapter-proposal-id={proposal.id}
    >
      <div className="gm-chapter-proposal-header">
        <div className="gm-chapter-proposal-title-row">
          <span className="gm-chapter-proposal-kind-pill">
            Chapter {proposal.chapter_number}
          </span>
          <strong className="gm-chapter-proposal-target">
            {proposal.chapter_title}
          </strong>
          <span className="gm-chapter-proposal-span">
            Turns #{proposal.start_turn_depth}–#{proposal.end_turn_depth}
          </span>
        </div>
        <div className="gm-chapter-proposal-header-right">
          {!isPending && onOpenChapter && (
            <button
              type="button"
              className="btn gm-chapter-open-link"
              onClick={() => onOpenChapter(proposal.chapter_id)}
            >
              <BookOpen size={12} />
              <span>Open Chapter</span>
            </button>
          )}
          <span
            className={`gm-chapter-proposal-status gm-chapter-proposal-status--${proposal.status}`}
          >
            {statusLabel}
          </span>
          {!isPending && (
            <button
              type="button"
              className="btn gm-chapter-proposal-collapse-btn"
              onClick={() => setIsExpanded((prev) => !prev)}
              aria-expanded={isExpanded}
              title={isExpanded ? "Collapse details" : "Expand details"}
            >
              <ChevronDown
                size={13}
                className={isExpanded ? "gm-chevron-up" : ""}
              />
            </button>
          )}
        </div>
      </div>

      {showBody && (
        <div className="gm-chapter-proposal-body">
          {proposal.rationale && (
            <p className="gm-chapter-proposal-rationale">{proposal.rationale}</p>
          )}

          {isPending && proposal.changes.length > 1 && (
            <div className="gm-chapter-proposal-bulk-bar">
              <span>
                {selectedIds.length} of {proposal.changes.length} selected
              </span>
              <div className="gm-chapter-proposal-bulk-actions">
                <button
                  type="button"
                  className="btn gm-chapter-bulk-btn"
                  disabled={
                    isBusy || selectedIds.length === proposal.changes.length
                  }
                  onClick={() =>
                    setSelectedIds(proposal.changes.map((c) => c.change_id))
                  }
                >
                  Select All
                </button>
                <button
                  type="button"
                  className="btn gm-chapter-bulk-btn"
                  disabled={isBusy || selectedIds.length === 0}
                  onClick={() => setSelectedIds([])}
                >
                  Clear
                </button>
              </div>
            </div>
          )}

          <div className="gm-chapter-proposal-changes">
            {proposal.changes.map((chg) => {
              const isSelected = selectedIds.includes(chg.change_id);
              const effAfter = editedValues[chg.change_id] ?? chg.after_text;
              const isEdited = chg.change_id in editedValues;
              const isEditingThis = editingChangeId === chg.change_id;
              const diffOps = buildChapterChangeDiffRows(chg, effAfter);
              const inlineErr = validationErrors[chg.change_id];
              const charLimit = getInlineCharLimit(chg.field);

              return (
                <div
                  key={chg.change_id}
                  className={`gm-chapter-change-row ${
                    !isPending && chg.applied
                      ? "gm-chapter-change-row--applied"
                      : ""
                  } ${
                    !isPending && !chg.applied
                      ? "gm-chapter-change-row--skipped"
                      : ""
                  }`}
                >
                  <div className="gm-chapter-change-top">
                    <label className="gm-chapter-change-check">
                      {isPending ? (
                        <input
                          type="checkbox"
                          checked={isSelected}
                          disabled={isBusy}
                          onChange={() => toggleId(chg.change_id)}
                        />
                      ) : (
                        <span
                          className={`gm-chapter-applied-dot ${
                            chg.applied ? "is-applied" : "is-skipped"
                          }`}
                          aria-label={chg.applied ? "Applied" : "Skipped"}
                        >
                          {chg.applied ? <Check size={11} /> : <X size={11} />}
                        </span>
                      )}
                      <span className="gm-chapter-change-label">{chg.label}</span>
                    </label>
                    <div className="gm-chapter-change-tools">
                      {isEdited && isPending && (
                        <button
                          type="button"
                          className="btn gm-chapter-mini-btn"
                          disabled={isBusy}
                          onClick={() =>
                            setEditedValues((prev) => {
                              const next = { ...prev };
                              delete next[chg.change_id];
                              return next;
                            })
                          }
                          title="Reset to Neuromancer's proposed text"
                        >
                          <RotateCcw size={11} />
                          <span>Reset</span>
                        </button>
                      )}
                      {isPending && (
                        <button
                          type="button"
                          className="btn gm-chapter-mini-btn"
                          disabled={isBusy}
                          onClick={() =>
                            setEditingChangeId((curr) =>
                              curr === chg.change_id ? null : chg.change_id
                            )
                          }
                        >
                          {isEditingThis ? (
                            <>
                              <Check size={11} />
                              <span>Done</span>
                            </>
                          ) : (
                            <>
                              <Pencil size={11} />
                              <span>Edit</span>
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  </div>

                  {chg.rationale && (
                    <div className="gm-chapter-change-rationale">
                      {chg.rationale}
                    </div>
                  )}

                  {isEditingThis && isPending ? (
                    <div className="gm-chapter-inline-editor">
                      {charLimit !== null ? (
                        <>
                          <input
                            type="text"
                            className="gm-chapter-inline-input"
                            value={effAfter}
                            maxLength={charLimit}
                            disabled={isBusy}
                            onChange={(e) =>
                              setEditedValues((prev) => ({
                                ...prev,
                                [chg.change_id]: e.target.value,
                              }))
                            }
                          />
                          <span className="gm-chapter-inline-count">
                            {effAfter.length} / {charLimit}
                          </span>
                        </>
                      ) : (
                        <textarea
                          className="gm-chapter-inline-textarea"
                          rows={5}
                          value={effAfter}
                          disabled={isBusy}
                          onChange={(e) =>
                            setEditedValues((prev) => ({
                              ...prev,
                              [chg.change_id]: e.target.value,
                            }))
                          }
                        />
                      )}
                    </div>
                  ) : (
                    <div className="gm-chapter-diff-box">
                      {chg.context_before && (
                        <div className="gm-chapter-diff-context">
                          …{chg.context_before}
                        </div>
                      )}
                      {diffOps.map((op, idx) => (
                        <div
                          key={`${chg.change_id}-op-${idx}`}
                          className={`gm-chapter-diff-line gm-chapter-diff-line--${op.kind}`}
                        >
                          <span className="gm-chapter-diff-gutter">
                            {op.kind === "removed"
                              ? "−"
                              : op.kind === "added"
                                ? "+"
                                : " "}
                          </span>
                          <span className="gm-chapter-diff-text">
                            {op.text || "\u00a0"}
                          </span>
                        </div>
                      ))}
                      {chg.context_after && (
                        <div className="gm-chapter-diff-context">
                          {chg.context_after}…
                        </div>
                      )}
                    </div>
                  )}

                  {inlineErr && (
                    <div className="gm-chapter-inline-err" role="alert">
                      {inlineErr}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {error && (
            <div className="gm-chapter-proposal-error" role="alert">
              <AlertTriangle size={13} />
              <span>{error}</span>
            </div>
          )}

          {isPending && (
            <div className="gm-chapter-proposal-footer">
              {onOpenChapter && (
                <button
                  type="button"
                  className="btn gm-chapter-open-link"
                  onClick={() => onOpenChapter(proposal.chapter_id)}
                >
                  <BookOpen size={12} />
                  <span>Open Chapter</span>
                </button>
              )}

              <div className="gm-chapter-proposal-actions">
                <button
                  type="button"
                  className="btn gm-chapter-dismiss-btn"
                  disabled={isBusy}
                  onClick={onCancel}
                >
                  <X size={12} />
                  <span>Dismiss</span>
                </button>
                <button
                  type="button"
                  className="btn btn-amber gm-chapter-apply-btn"
                  disabled={
                    isBusy || selectedIds.length === 0 || hasValidationError
                  }
                  onClick={() => onConfirm(selectedIds, editedValues)}
                >
                  {isBusy ? (
                    <Loader2 size={12} className="spinning" />
                  ) : (
                    <CheckCheck size={12} />
                  )}
                  <span>
                    {isBusy
                      ? "Applying…"
                      : `Apply Selected (${selectedIds.length})`}
                  </span>
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
