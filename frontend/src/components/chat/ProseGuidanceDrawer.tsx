import React from "react";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  Plus,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import type { MechanicsTopicId, ProseGuidanceEntry } from "../../types";
import { PROSE_GUIDANCE_MAX_CHARS } from "../../utils/mentions";
import { isImeComposing } from "../../utils/keyboard";
import {
  canAddProseGuidanceEntry,
  getMaxLengthForProseGuidanceRow,
} from "../../utils/proseGuidance";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";

export interface ProseGuidanceCollapsedBarProps {
  nonEmptyCount: number;
  autoCount?: number;
  firstEntryPreview: string | null;
  totalChars: number;
  isPulsing?: boolean;
  onExpand: () => void;
  onClearAll: () => void;
}

export const ProseGuidanceCollapsedBar: React.FC<
  ProseGuidanceCollapsedBarProps
> = ({
  nonEmptyCount,
  autoCount = 0,
  firstEntryPreview,
  totalChars,
  isPulsing = false,
  onExpand,
  onClearAll,
}) => {
  if (nonEmptyCount <= 0) return null;

  return (
    <div
      className={`prose-guidance-collapsed-bar${
        isPulsing ? " prose-guidance-collapsed-bar--pulse" : ""
      }`}
    >
      <button
        type="button"
        className="prose-guidance-collapsed-trigger"
        aria-expanded={false}
        onClick={onExpand}
        title="Click to inspect or edit ephemeral prose guidance for the next turn"
      >
        <Sparkles size={12} className="prose-guidance-sparkle" />
        <span className="prose-guidance-collapsed-title">Prose Guidance</span>
        <span className="prose-guidance-count-badge">{nonEmptyCount}</span>
        {autoCount > 0 && (
          <span className="prose-guidance-auto-badge">
            {autoCount === nonEmptyCount ? "Auto" : `${autoCount} Auto`}
          </span>
        )}
        {nonEmptyCount === 1 && firstEntryPreview && (
          <span className="prose-guidance-collapsed-preview">
            {firstEntryPreview}
          </span>
        )}
        <span
          className={`prose-guidance-budget-pill${
            totalChars >= PROSE_GUIDANCE_MAX_CHARS
              ? " prose-guidance-budget-pill--limit"
              : ""
          }`}
        >
          {totalChars}/{PROSE_GUIDANCE_MAX_CHARS}
        </span>
        <ChevronUp size={13} className="prose-guidance-collapsed-chevron" />
      </button>
      <button
        type="button"
        className="prose-guidance-collapsed-clear"
        aria-label={
          autoCount > 0
            ? "Clear guidance and snooze active Auto hints"
            : "Clear all prose guidance"
        }
        title={
          autoCount > 0
            ? "Clear manual hints & snooze Auto hints for 10 turns"
            : "Clear all prose guidance"
        }
        onClick={onClearAll}
      >
        <X size={12} />
      </button>
    </div>
  );
};

export interface ProseGuidanceDrawerProps {
  entries: ProseGuidanceEntry[];
  totalChars: number;
  notice?: string | null;
  autoModeEnabled?: boolean;
  autoModePausedForEdit?: boolean;
  onAddEntry: () => void;
  onUpdateEntry: (id: string, text: string) => void;
  onRemoveEntry: (id: string) => void;
  onClearAll: () => void;
  onCollapse: () => void;
  onToggleAutoMode?: (enabled: boolean) => void;
  onOpenProseVariety?: () => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  registerRowInputRef?: (id: string, el: HTMLInputElement | null) => void;
}

export const ProseGuidanceDrawer: React.FC<ProseGuidanceDrawerProps> = ({
  entries,
  totalChars,
  notice = null,
  autoModeEnabled = false,
  autoModePausedForEdit = false,
  onAddEntry,
  onUpdateEntry,
  onRemoveEntry,
  onClearAll,
  onCollapse,
  onToggleAutoMode,
  onOpenProseVariety,
  onOpenMechanicsHelp,
  registerRowInputRef,
}) => {
  const atCap = totalChars >= PROSE_GUIDANCE_MAX_CHARS;
  const canAdd = canAddProseGuidanceEntry(entries);

  const handleDrawerKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onCollapse();
    }
  };

  return (
    <div
      className="prose-guidance-drawer-box"
      role="region"
      aria-label="Prose Guidance"
      onKeyDown={handleDrawerKeyDown}
    >
      <div className="prose-guidance-drawer-header">
        <div className="prose-guidance-drawer-title">
          <Sparkles size={14} />
          <span>Prose Guidance (Next Turn Only)</span>
          <MechanicsHelpButton
            topicId="directing-prose-diagnostics"
            label="Prose Guidance"
            onOpenHelp={onOpenMechanicsHelp}
          />
        </div>

        <div className="prose-guidance-drawer-actions">
          {autoModePausedForEdit && (
            <span className="prose-guidance-paused-note">
              Auto paused while editing
            </span>
          )}
          {onToggleAutoMode && (
            <button
              type="button"
              className={`btn prose-guidance-auto-toggle${
                autoModeEnabled ? " is-enabled" : ""
              }`}
              aria-pressed={autoModeEnabled}
              onClick={() => onToggleAutoMode(!autoModeEnabled)}
              title="Toggle automatic Prose Variety steering hints"
            >
              <span>Auto: {autoModeEnabled ? "On" : "Off"}</span>
            </button>
          )}
          {onOpenProseVariety && (
            <button
              type="button"
              className="btn prose-guidance-variety-link"
              onClick={onOpenProseVariety}
              title="Open Context Health → Prose Variety diagnostics"
            >
              <Activity size={12} />
              <span>Prose Variety</span>
            </button>
          )}
          <span
            className={`prose-guidance-budget-pill${
              atCap ? " prose-guidance-budget-pill--limit" : ""
            }`}
            title={`${totalChars} of ${PROSE_GUIDANCE_MAX_CHARS} characters used`}
          >
            {totalChars} / {PROSE_GUIDANCE_MAX_CHARS}
          </span>
          {entries.length > 0 && (
            <button
              type="button"
              className="btn prose-guidance-clear-all-btn"
              onClick={onClearAll}
            >
              Clear All
            </button>
          )}
          <button
            type="button"
            className="btn prose-guidance-collapse-btn"
            aria-label="Collapse Prose Guidance"
            title="Collapse Prose Guidance (Escape)"
            onClick={onCollapse}
          >
            <ChevronDown size={13} />
          </button>
        </div>
      </div>

      {notice && (
        <div className="prose-guidance-notice" role="status">
          {notice}
        </div>
      )}

      {entries.length > 0 && (
        <div className="prose-guidance-rows">
          {entries.map((entry, idx) => {
            const rowMaxLen = getMaxLengthForProseGuidanceRow(entries, entry.id);
            const isAuto = entry.source === "auto";
            return (
              <div
                key={entry.id}
                className={`prose-guidance-row${isAuto ? " is-auto" : ""}`}
              >
                <span className="prose-guidance-row-idx">{idx + 1}.</span>
                {isAuto && (
                  <span
                    className="prose-guidance-auto-badge"
                    title={
                      entry.triggerReason
                        ? `Auto-staged (${entry.triggerReason}) — edit to customize`
                        : "Auto-staged by Prose Variety"
                    }
                  >
                    Auto
                  </span>
                )}
                <input
                  ref={(el) => registerRowInputRef?.(entry.id, el)}
                  type="text"
                  className="prose-guidance-row-input"
                  aria-label={`Prose guidance entry ${idx + 1}`}
                  placeholder="Steer style, pacing, or variety for the next turn..."
                  value={entry.text}
                  maxLength={rowMaxLen}
                  onChange={(e) => onUpdateEntry(entry.id, e.target.value)}
                  onKeyDown={(e) => {
                    if (isImeComposing(e)) return;
                    if (e.key === "Enter") {
                      e.preventDefault();
                      e.stopPropagation();
                      onAddEntry();
                    } else if (e.key === "Escape") {
                      e.preventDefault();
                      e.stopPropagation();
                      onCollapse();
                    }
                  }}
                />
                <button
                  type="button"
                  className="btn prose-guidance-row-remove"
                  aria-label={
                    isAuto
                      ? `Snooze auto guidance entry ${idx + 1}`
                      : `Remove guidance entry ${idx + 1}`
                  }
                  title={
                    isAuto
                      ? "Snooze this pattern for 10 turns"
                      : "Remove guidance entry"
                  }
                  onClick={() => onRemoveEntry(entry.id)}
                >
                  <Trash2 size={12} />
                </button>
              </div>
            );
          })}
        </div>
      )}

      <div className="prose-guidance-drawer-footer">
        <button
          type="button"
          className="btn prose-guidance-add-btn"
          disabled={!canAdd}
          onClick={onAddEntry}
          title={
            !canAdd
              ? `Character limit (${PROSE_GUIDANCE_MAX_CHARS}) reached`
              : "Add another prose guidance entry"
          }
        >
          <Plus size={12} />
          <span>Add guidance</span>
        </button>
        <span className="prose-guidance-ephemeral-note">
          Applies to next turn only — Auto hints re-evaluate after each turn.
        </span>
      </div>
    </div>
  );
};
