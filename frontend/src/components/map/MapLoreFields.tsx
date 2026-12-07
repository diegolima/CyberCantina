import React from "react";
import type { MagicContextRef } from "../../types";
import { useMagicWand } from "../../hooks/useMagicWand";
import { MagicWandButton } from "../MagicWandButton";

interface LoreContentFieldProps {
  value: string;
  onChange: (nextValue: string) => void;
  disabled: boolean;
  rows?: number;
  placeholder?: string;
  contextRef: MagicContextRef;
  contextKey: string;
  showWand: boolean;
}

export const LoreContentField: React.FC<LoreContentFieldProps> = ({
  value,
  onChange,
  disabled,
  rows = 2,
  placeholder = "Lore details...",
  contextRef,
  contextKey,
  showWand,
}) => {
  const wand = useMagicWand({
    fieldRole: "lore_content",
    value,
    onChange,
    contextRef,
    contextKey,
    disabled: disabled || !showWand,
    singleLine: false,
    maxWords: 80,
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 6,
        }}
      >
        <label style={{ fontSize: "0.68rem", color: "var(--text-secondary)", margin: 0 }}>
          Lore Details
        </label>
        {showWand && (
          <MagicWandButton
            wand={wand}
            isInputEmpty={!value.trim()}
            isSlashCommand={false}
            variant="compact"
            compactLabel="Draft Lore"
            iconAccent="amber"
          />
        )}
      </div>
      <textarea
        className="field-textarea"
        rows={rows}
        placeholder={placeholder}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
};

interface HistoryLoreMetaFieldsProps {
  eventTimestamp: string;
  isMajorEvent: boolean;
  allowsMajorEvent: boolean;
  disabled?: boolean;
  onChangeTimestamp: (nextValue: string) => void;
  onChangeMajorEvent: (nextValue: boolean) => void;
}

export const HistoryLoreMetaFields: React.FC<HistoryLoreMetaFieldsProps> = ({
  eventTimestamp,
  isMajorEvent,
  allowsMajorEvent,
  disabled = false,
  onChangeTimestamp,
  onChangeMajorEvent,
}) => (
  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
    <input
      className="field-input"
      style={{ flex: 1, minWidth: 150 }}
      maxLength={64}
      placeholder="Event date / timestamp (optional)"
      value={eventTimestamp}
      disabled={disabled}
      onChange={(e) => onChangeTimestamp(e.target.value)}
    />
    {allowsMajorEvent && (
      <label className="codex-major-event-toggle">
        <input
          type="checkbox"
          checked={isMajorEvent}
          disabled={disabled}
          onChange={(e) => onChangeMajorEvent(e.target.checked)}
        />
        <span>Major Event</span>
      </label>
    )}
  </div>
);
