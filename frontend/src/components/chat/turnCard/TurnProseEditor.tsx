import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, RotateCcw, Save, X } from "lucide-react";

export interface TurnProseEditorProps {
  turnId: string;
  initialProse: string;
  isEdited: boolean;
  isSaving: boolean;
  isReverting: boolean;
  error: string | null;
  sharedBranchCount: number;
  onSave: (turnId: string, rawProse: string) => Promise<void> | void;
  onCancel: () => void;
  onRevert?: (turnId: string) => Promise<void> | void;
}

export const TurnProseEditor: React.FC<TurnProseEditorProps> = ({
  turnId,
  initialProse,
  isEdited,
  isSaving,
  isReverting,
  error,
  sharedBranchCount,
  onSave,
  onCancel,
  onRevert,
}) => {
  const [draft, setDraft] = useState(initialProse);
  const [localError, setLocalError] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    setDraft(initialProse);
    setLocalError(null);
  }, [turnId, initialProse]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(480, Math.max(110, el.scrollHeight))}px`;
  }, [draft]);

  const busy = isSaving || isReverting;
  const displayError = localError || error;

  const handleSave = () => {
    if (busy) return;
    if (!draft.trim()) {
      setLocalError("Prose cannot be empty.");
      return;
    }
    setLocalError(null);
    void onSave(turnId, draft);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      e.nativeEvent.stopImmediatePropagation?.();
      if (!busy) onCancel();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      handleSave();
    }
  };

  const handleContainerKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      e.nativeEvent.stopImmediatePropagation?.();
      if (!busy) onCancel();
    }
  };

  return (
    <div
      className="turn-prose-editor"
      data-turn-prose-editor={turnId}
      onKeyDown={handleContainerKeyDown}
    >
      <p className="turn-prose-editor-note">
        Edits prose only — mood, inventory, and world state stay unchanged.
      </p>

      {sharedBranchCount > 1 && (
        <div className="turn-prose-editor-warning" role="status">
          <AlertTriangle size={13} aria-hidden="true" />
          <span>
            Shared with {sharedBranchCount} branches — this edit updates all of them.
          </span>
        </div>
      )}

      <textarea
        ref={textareaRef}
        className="turn-prose-editor-textarea"
        value={draft}
        disabled={busy}
        aria-label="Edit turn prose"
        onChange={(e) => {
          setDraft(e.target.value);
          if (localError) setLocalError(null);
        }}
        onKeyDown={handleKeyDown}
        onPointerDown={(e) => e.stopPropagation()}
      />

      {displayError && (
        <div className="turn-prose-editor-error" role="alert">
          {displayError}
        </div>
      )}

      <div className="turn-prose-editor-actions">
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          {isEdited && onRevert && (
            <button
              type="button"
              className="btn turn-action-btn"
              disabled={busy}
              onClick={() => void onRevert(turnId)}
              title="Restore the model's original prose for this turn"
            >
              <RotateCcw size={12} />
              <span>{isReverting ? "Reverting..." : "Revert to Original"}</span>
            </button>
          )}
          <span className="turn-prose-editor-hint">
            Ctrl/Cmd+Enter to save · Esc to cancel
          </span>
        </div>

        <div className="turn-prose-editor-actions-right">
          <button
            type="button"
            className="btn turn-action-btn"
            disabled={busy}
            onClick={onCancel}
          >
            <X size={12} />
            <span>Cancel</span>
          </button>
          <button
            type="button"
            className="btn btn-primary turn-action-btn"
            disabled={busy || !draft.trim()}
            onClick={handleSave}
          >
            <Save size={12} />
            <span>{isSaving ? "Saving..." : "Save"}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
