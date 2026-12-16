import React, { useState } from "react";
import { Check, Pencil, X } from "lucide-react";
import type { WorkspaceGmChangeItem } from "../../types";
import {
  ALLOWLISTED_OBJECT_INLINE_SUBFIELDS,
  formatProposalValueSummary,
  getEffectiveChangeValue,
  mergeObjectSubfieldEdit,
} from "../../utils/workspaceGmProposalHelpers";
import { TagChipsInput } from "../TagChipsInput";

export interface WorkspaceGmChangeRowProps {
  change: WorkspaceGmChangeItem;
  isPendingCard: boolean;
  isSelected: boolean;
  isRequiredLocked?: boolean;
  isBusy: boolean;
  editedMap: Record<string, unknown>;
  onToggleSelected: (changeId: string) => void;
  onUpdateEditedValue: (changeId: string, nextValue: unknown) => void;
}

const OP_LABELS: Record<WorkspaceGmChangeItem["op"], string> = {
  set: "Set",
  add_item: "Add",
  update_item: "Update",
  remove_item: "Remove",
};

function renderDiffValue(val: unknown): React.ReactNode {
  if (Array.isArray(val)) {
    if (val.length === 0) {
      return <span className="wgm-prop-empty">[] (none)</span>;
    }
    return (
      <span className="wgm-prop-chip-list">
        {val.map((item, idx) => (
          <span key={`${idx}-${String(item)}`} className="wgm-prop-chip">
            {String(item)}
          </span>
        ))}
      </span>
    );
  }
  const text = formatProposalValueSummary(val);
  if (text === "— (empty)") {
    return <span className="wgm-prop-empty">{text}</span>;
  }
  return <span className="wgm-prop-text">{text}</span>;
}

export const WorkspaceGmChangeRow: React.FC<WorkspaceGmChangeRowProps> = ({
  change,
  isPendingCard,
  isSelected,
  isRequiredLocked = false,
  isBusy,
  editedMap,
  onToggleSelected,
  onUpdateEditedValue,
}) => {
  const [isEditing, setIsEditing] = useState(false);
  const canEdit =
    isPendingCard &&
    change.editable_inline &&
    change.value_kind !== "boolean" &&
    change.op !== "remove_item" &&
    !isBusy;
  const effAfter = getEffectiveChangeValue(change, editedMap);
  const [numberDraft, setNumberDraft] = useState<string>(() =>
    typeof effAfter === "number" && Number.isFinite(effAfter) ? String(effAfter) : ""
  );

  const renderObjectSubfieldEditor = (obj: Record<string, unknown>) => {
    const editableEntries = Object.entries(obj).filter(([key]) =>
      ALLOWLISTED_OBJECT_INLINE_SUBFIELDS.has(key)
    );
    if (editableEntries.length === 0) {
      return (
        <span className="wgm-prop-empty">
          No inline-editable subfields for this structured item.
        </span>
      );
    }

    const updateSub = (key: string, nextSub: unknown) => {
      const merged = mergeObjectSubfieldEdit(
        change.after,
        editedMap,
        change.change_id,
        key,
        nextSub
      );
      onUpdateEditedValue(change.change_id, merged);
    };

    return (
      <div className="wgm-prop-obj-editor">
        {editableEntries.map(([subKey, subVal]) => {
          if (Array.isArray(subVal)) {
            return (
              <div key={subKey} className="wgm-prop-sub-field">
                <span className="wgm-prop-sub-label">{subKey}</span>
                <TagChipsInput
                  value={subVal.map((v) => String(v))}
                  onChange={(nextTags) => updateSub(subKey, nextTags)}
                  accentVariant="violet"
                  placeholder={`Add ${subKey} & press Enter…`}
                />
              </div>
            );
          }
          if (typeof subVal === "boolean") {
            return (
              <label key={subKey} className="wgm-prop-sub-check">
                <input
                  type="checkbox"
                  checked={subVal}
                  onChange={(e) => updateSub(subKey, e.target.checked)}
                />
                <span>{subKey}</span>
              </label>
            );
          }
          if (typeof subVal === "number") {
            return (
              <label key={subKey} className="wgm-prop-sub-field">
                <span className="wgm-prop-sub-label">{subKey}</span>
                <input
                  type="number"
                  step="0.05"
                  className="wgm-prop-input"
                  value={Number.isFinite(subVal) ? subVal : 0}
                  onChange={(e) => updateSub(subKey, Number(e.target.value))}
                />
              </label>
            );
          }
          const strVal = subVal === null || subVal === undefined ? "" : String(subVal);
          const isLong =
            subKey === "content" ||
            subKey === "snippet" ||
            subKey === "summary" ||
            strVal.length > 90;
          return (
            <label key={subKey} className="wgm-prop-sub-field">
              <span className="wgm-prop-sub-label">{subKey}</span>
              {isLong ? (
                <textarea
                  className="wgm-prop-textarea"
                  rows={3}
                  value={strVal}
                  onChange={(e) => updateSub(subKey, e.target.value)}
                />
              ) : (
                <input
                  type="text"
                  className="wgm-prop-input"
                  value={strVal}
                  onChange={(e) => updateSub(subKey, e.target.value)}
                />
              )}
            </label>
          );
        })}
      </div>
    );
  };

  const renderInlineEditor = () => {
    if (change.value_kind === "string_list") {
      const listVal = Array.isArray(effAfter)
        ? effAfter.map((v) => String(v))
        : [];
      return (
        <div className="wgm-prop-editor-box">
          <TagChipsInput
            value={listVal}
            onChange={(nextTags) => onUpdateEditedValue(change.change_id, nextTags)}
            accentVariant="violet"
            placeholder="Add entry & press Enter…"
          />
        </div>
      );
    }

    if (change.value_kind === "number") {
      const isClearedNull = effAfter === null;
      const fallbackRestoreVal =
        typeof change.after === "number" && Number.isFinite(change.after)
          ? change.after
          : typeof change.before === "number" && Number.isFinite(change.before)
          ? change.before
          : change.min_value ?? 0;
      return (
        <div className="wgm-prop-editor-box">
          <input
            type="number"
            className="wgm-prop-input"
            min={change.min_value ?? undefined}
            max={change.max_value ?? undefined}
            step={change.field_path === "container.depth" ? 1 : "any"}
            disabled={Boolean(change.nullable && isClearedNull)}
            value={isClearedNull ? "" : numberDraft}
            onChange={(e) => {
              const nextText = e.target.value;
              setNumberDraft(nextText);
              const trimmed = nextText.trim();
              if (trimmed === "") return;
              const parsed = Number(trimmed);
              if (Number.isFinite(parsed)) {
                onUpdateEditedValue(change.change_id, parsed);
              }
            }}
            onBlur={() => {
              const trimmed = numberDraft.trim();
              if (trimmed === "" || !Number.isFinite(Number(trimmed))) {
                setNumberDraft(
                  typeof effAfter === "number" && Number.isFinite(effAfter)
                    ? String(effAfter)
                    : ""
                );
              }
            }}
          />
          {change.nullable && (
            <label className="wgm-prop-sub-check">
              <input
                type="checkbox"
                checked={isClearedNull}
                onChange={(e) => {
                  const cleared = e.target.checked;
                  const nextVal = cleared ? null : fallbackRestoreVal;
                  setNumberDraft(cleared ? "" : String(fallbackRestoreVal));
                  onUpdateEditedValue(change.change_id, nextVal);
                }}
              />
              <span>Clear / Inherit default</span>
            </label>
          )}
        </div>
      );
    }

    if (
      change.value_kind === "string" &&
      Array.isArray(change.allowed_values) &&
      change.allowed_values.length > 0
    ) {
      const currentOption =
        typeof effAfter === "string" &&
        change.allowed_values.includes(effAfter)
          ? effAfter
          : change.allowed_values[0];
      return (
        <div className="wgm-prop-editor-box">
          <select
            className="wgm-prop-input"
            value={currentOption}
            onChange={(e) =>
              onUpdateEditedValue(change.change_id, e.target.value)
            }
          >
            {change.allowed_values.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </select>
        </div>
      );
    }

    if (change.value_kind === "multiline") {
      return (
        <div className="wgm-prop-editor-box">
          <textarea
            className="wgm-prop-textarea"
            rows={4}
            value={typeof effAfter === "string" ? effAfter : String(effAfter ?? "")}
            onChange={(e) => onUpdateEditedValue(change.change_id, e.target.value)}
          />
        </div>
      );
    }

    if (
      change.value_kind === "object" &&
      effAfter &&
      typeof effAfter === "object" &&
      !Array.isArray(effAfter)
    ) {
      return (
        <div className="wgm-prop-editor-box">
          {renderObjectSubfieldEditor(effAfter as Record<string, unknown>)}
        </div>
      );
    }

    const isNullableStringClear = Boolean(change.nullable && effAfter === null);
    const fallbackStringRestore =
      typeof change.after === "string"
        ? change.after
        : typeof change.before === "string"
        ? change.before
        : "";
    return (
      <div className="wgm-prop-editor-box">
        <input
          type="text"
          className="wgm-prop-input"
          disabled={isNullableStringClear}
          value={
            isNullableStringClear
              ? ""
              : typeof effAfter === "string"
              ? effAfter
              : String(effAfter ?? "")
          }
          onChange={(e) => onUpdateEditedValue(change.change_id, e.target.value)}
        />
        {change.nullable && (
          <label className="wgm-prop-sub-check">
            <input
              type="checkbox"
              checked={isNullableStringClear}
              onChange={(e) =>
                onUpdateEditedValue(
                  change.change_id,
                  e.target.checked ? null : fallbackStringRestore
                )
              }
            />
            <span>Clear / Inherit default</span>
          </label>
        )}
      </div>
    );
  };

  const statusTag =
    !isPendingCard && change.item_status === "applied"
      ? "Applied"
      : !isPendingCard && change.item_status === "skipped"
      ? "Skipped"
      : null;

  const rowStateClass = isPendingCard
    ? isSelected
      ? "wgm-prop-row--selected"
      : "wgm-prop-row--unchecked"
    : change.item_status === "applied"
    ? "wgm-prop-row--applied"
    : "wgm-prop-row--skipped";

  return (
    <div className={`wgm-prop-row ${rowStateClass}`}>
      <div className="wgm-prop-row-head">
        {isPendingCard ? (
          <input
            type="checkbox"
            className="wgm-prop-checkbox"
            checked={isSelected}
            disabled={isBusy || isRequiredLocked}
            title={
              isRequiredLocked
                ? "Required field for creating a new cast member"
                : undefined
            }
            aria-label={`Select ${change.label}`}
            onChange={() => onToggleSelected(change.change_id)}
          />
        ) : (
          <span
            className={`wgm-prop-done-mark ${
              change.item_status === "applied"
                ? "wgm-prop-done-mark--applied"
                : "wgm-prop-done-mark--skipped"
            }`}
          >
            {change.item_status === "applied" ? <Check size={11} /> : <X size={11} />}
          </span>
        )}

        <span className={`wgm-prop-op wgm-prop-op--${change.op}`}>
          {OP_LABELS[change.op]}
        </span>
        <strong className="wgm-prop-label">{change.label}</strong>

        {isPendingCard && !isSelected && (
          <span className="wgm-prop-item-status wgm-prop-item-status--skipping">
            Skipping
          </span>
        )}

        {statusTag && (
          <span className={`wgm-prop-item-status wgm-prop-item-status--${change.item_status}`}>
            {statusTag}
          </span>
        )}

        {canEdit && (
          <button
            type="button"
            className="wgm-prop-edit-btn"
            onClick={() => {
              if (!isEditing && change.value_kind === "number") {
                setNumberDraft(
                  typeof effAfter === "number" && Number.isFinite(effAfter)
                    ? String(effAfter)
                    : ""
                );
              }
              setIsEditing((prev) => !prev);
            }}
            aria-label={isEditing ? `Finish editing ${change.label}` : `Edit ${change.label}`}
          >
            <Pencil size={11} />
            <span>{isEditing ? "Done" : "Edit"}</span>
          </button>
        )}
      </div>

      {change.rationale && (
        <p className="wgm-prop-rationale">{change.rationale}</p>
      )}

      <div className="wgm-prop-diff">
        {change.op !== "add_item" && (
          <div className="wgm-prop-diff-col wgm-prop-diff-col--before">
            <span className="wgm-prop-diff-caption">Before</span>
            <div className="wgm-prop-diff-val">{renderDiffValue(change.before)}</div>
          </div>
        )}
        {change.op !== "remove_item" && (
          <div className="wgm-prop-diff-col wgm-prop-diff-col--after">
            <span className="wgm-prop-diff-caption">After</span>
            <div className="wgm-prop-diff-val">{renderDiffValue(effAfter)}</div>
          </div>
        )}
      </div>

      {canEdit && isEditing && renderInlineEditor()}
    </div>
  );
};
