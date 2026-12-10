import React, { useState } from "react";
import { BellOff, Sparkles } from "lucide-react";
import type {
  ProseAutoSensitivity,
  ProseAutoSnoozeRecord,
} from "../../../types";

const SENSITIVITY_OPTIONS: ReadonlyArray<{
  id: ProseAutoSensitivity;
  label: string;
  desc: string;
}> = [
  { id: "gentle", label: "Gentle", desc: "4+ of last 6 turns" },
  { id: "balanced", label: "Balanced", desc: "3+ of last 5 turns" },
  { id: "strict", label: "Strict", desc: "2+ of last 4 turns" },
];

export interface ProseAutoModeBarProps {
  autoModeEnabled: boolean;
  autoSensitivity: ProseAutoSensitivity;
  activeAutoCount: number;
  snoozedHints: readonly ProseAutoSnoozeRecord[];
  activeDepth: number;
  selectedWindow?: number;
  isUpdating?: boolean;
  onToggleAutoMode?: (enabled: boolean) => void;
  onChangeSensitivity?: (sensitivity: ProseAutoSensitivity) => void;
  onUnmuteSnooze?: (hintId: string) => void;
}

export const ProseAutoModeBar: React.FC<ProseAutoModeBarProps> = ({
  autoModeEnabled,
  autoSensitivity,
  activeAutoCount,
  snoozedHints,
  activeDepth,
  selectedWindow,
  isUpdating = false,
  onToggleAutoMode,
  onChangeSensitivity,
  onUnmuteSnooze,
}) => {
  const [snoozesExpanded, setSnoozesExpanded] = useState(false);

  return (
    <div className="prose-auto-bar">
      <div className="prose-auto-bar-main">
        <div className="prose-auto-bar-left">
          <button
            type="button"
            role="switch"
            aria-checked={autoModeEnabled}
            className={`prose-auto-switch${autoModeEnabled ? " is-on" : ""}`}
            disabled={isUpdating || !onToggleAutoMode}
            onClick={() => onToggleAutoMode?.(!autoModeEnabled)}
            title="Automatically stage top recurring prose tics as @narrator guidance and remove once they subside"
          >
            <Sparkles size={12} aria-hidden="true" />
            <span>Auto Mode: {autoModeEnabled ? "On" : "Off"}</span>
          </button>

          {autoModeEnabled && (
            <div
              className="prose-auto-sensitivity-group"
              role="group"
              aria-label="Auto Mode sensitivity"
            >
              {SENSITIVITY_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`prose-auto-sensitivity-btn${
                    autoSensitivity === opt.id ? " is-active" : ""
                  }`}
                  disabled={isUpdating || !onChangeSensitivity}
                  title={opt.desc}
                  onClick={() => onChangeSensitivity?.(opt.id)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="prose-auto-bar-right">
          {autoModeEnabled &&
            selectedWindow !== undefined &&
            selectedWindow !== 20 && (
              <span className="prose-auto-window-note">
                Auto Mode stages hints from the trailing 20 turns
              </span>
            )}
          {autoModeEnabled && (
            <span className="prose-auto-active-count">
              {activeAutoCount}/3 active
            </span>
          )}
          {snoozedHints.length > 0 && (
            <button
              type="button"
              className="prose-auto-snooze-toggle"
              aria-expanded={snoozesExpanded}
              onClick={() => setSnoozesExpanded((prev) => !prev)}
            >
              <BellOff size={11} aria-hidden="true" />
              <span>Snoozed ({snoozedHints.length})</span>
            </button>
          )}
        </div>
      </div>

      {snoozesExpanded && snoozedHints.length > 0 && (
        <div className="prose-auto-snooze-list">
          {snoozedHints.map((sn) => {
            const remaining = Math.max(
              0,
              sn.snoozed_at_depth + sn.snooze_turns - activeDepth
            );
            return (
              <div key={sn.hint_id} className="prose-auto-snooze-item">
                <span className="prose-auto-snooze-label">
                  {sn.label || sn.hint_id}
                </span>
                <span className="prose-auto-snooze-turns">
                  {remaining > 0 ? `${remaining}t left` : "expiring"}
                </span>
                {onUnmuteSnooze && (
                  <button
                    type="button"
                    className="prose-auto-unmute-btn"
                    disabled={isUpdating}
                    onClick={() => onUnmuteSnooze(sn.hint_id)}
                  >
                    Unmute
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
