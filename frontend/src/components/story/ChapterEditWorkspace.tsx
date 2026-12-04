import React from "react";
import { Check, ChevronDown, ChevronRight, X } from "lucide-react";
import { MarkdownEditor } from "../shared/MarkdownEditor";
import { ChapterMarkdown } from "./ChapterMarkdown";

export interface ChapterEditWorkspaceProps {
  chapterNumber: number;
  editTitle: string;
  editSummary: string;
  editProse: string;
  showMetaFields: boolean;
  isDirty: boolean;
  savedJustNow: boolean;
  busyAction: boolean;
  hasPendingExit: boolean;
  onChangeTitle: (next: string) => void;
  onChangeSummary: (next: string) => void;
  onChangeProse: (next: string) => void;
  onToggleMetaFields: () => void;
  onSave: (exitAfterSave: boolean) => Promise<boolean>;
  onCancelEdit: () => void;
  onKeepEditing: () => void;
  onDiscardPendingExit: () => void;
  onSaveAndLeavePendingExit: () => void;
}

export const ChapterEditWorkspace: React.FC<ChapterEditWorkspaceProps> = ({
  chapterNumber,
  editTitle,
  editSummary,
  editProse,
  showMetaFields,
  isDirty,
  savedJustNow,
  busyAction,
  hasPendingExit,
  onChangeTitle,
  onChangeSummary,
  onChangeProse,
  onToggleMetaFields,
  onSave,
  onCancelEdit,
  onKeepEditing,
  onDiscardPendingExit,
  onSaveAndLeavePendingExit,
}) => {
  return (
    <div className="story-chapter-edit-workspace">
      {hasPendingExit && (
        <div className="story-chapter-unsaved-banner" role="alert">
          <span>You have unsaved changes to this chapter.</span>
          <div className="story-chapter-unsaved-actions">
            <button
              type="button"
              className="btn btn-sm"
              onClick={onKeepEditing}
              disabled={busyAction}
            >
              Keep Editing
            </button>
            <button
              type="button"
              className="btn btn-sm btn-danger"
              onClick={onDiscardPendingExit}
              disabled={busyAction}
            >
              Discard Changes
            </button>
            <button
              type="button"
              className="btn btn-sm btn-amber"
              onClick={onSaveAndLeavePendingExit}
              disabled={busyAction || !isDirty}
            >
              Save &amp; Leave
            </button>
          </div>
        </div>
      )}

      <div className="story-chapter-meta-collapse">
        <button
          type="button"
          className="story-chapter-meta-toggle"
          onClick={onToggleMetaFields}
          aria-expanded={showMetaFields}
        >
          {showMetaFields ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          <span className="story-chapter-meta-label">Title &amp; Card Summary</span>
          <span className="story-chapter-meta-preview">
            {editTitle.trim() || `Chapter ${chapterNumber}`}
            {editSummary.trim() ? ` — ${editSummary.trim()}` : ""}
          </span>
        </button>
        {showMetaFields && (
          <div className="story-chapter-meta-fields">
            <div className="form-group">
              <label htmlFor="story-chapter-edit-title">Chapter Title</label>
              <input
                id="story-chapter-edit-title"
                type="text"
                className="field-input"
                maxLength={120}
                value={editTitle}
                onChange={(e) => onChangeTitle(e.target.value)}
                disabled={busyAction}
              />
            </div>
            <div className="form-group">
              <label htmlFor="story-chapter-edit-summary">
                One-Line Card Summary
              </label>
              <input
                id="story-chapter-edit-summary"
                type="text"
                className="field-input"
                maxLength={280}
                value={editSummary}
                onChange={(e) => onChangeSummary(e.target.value)}
                disabled={busyAction}
              />
            </div>
          </div>
        )}
      </div>

      <MarkdownEditor
        value={editProse}
        onChange={onChangeProse}
        renderPreview={(md) => <ChapterMarkdown content={md} variant="preview" />}
        disabled={busyAction}
        isDirty={isDirty}
        savedJustNow={savedJustNow}
        onSaveShortcut={() => {
          void onSave(false);
        }}
      />

      <div className="story-chapter-edit-footer">
        <button
          type="button"
          className="btn"
          onClick={onCancelEdit}
          disabled={busyAction}
        >
          <X size={13} />
          <span>Cancel</span>
        </button>
        <button
          type="button"
          className="btn"
          onClick={() => void onSave(false)}
          disabled={busyAction || !isDirty}
          title={
            isDirty
              ? "Save changes and stay in editor (Ctrl/Cmd+S)"
              : "No unsaved changes"
          }
        >
          <Check size={13} />
          <span>{busyAction ? "Saving..." : "Save"}</span>
        </button>
        <button
          type="button"
          className="btn btn-amber"
          onClick={() => void onSave(true)}
          disabled={busyAction || !isDirty}
          title={
            isDirty
              ? "Save changes and return to reader"
              : "No unsaved changes"
          }
        >
          <Check size={13} />
          <span>{busyAction ? "Saving..." : "Save & Close"}</span>
        </button>
      </div>
    </div>
  );
};
