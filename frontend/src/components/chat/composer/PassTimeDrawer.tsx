import React from "react";
import { Clock, X } from "lucide-react";
import type { NarrativeMode } from "../../../types";
import { isImeComposing } from "../../../utils/keyboard";
import { isWorldClockParseable } from "../../../utils/movementHelpers";
import { PASS_TIME_DURATION_PRESETS } from "./composerHelpers";
import {
  PASS_TIME_QUICK_DAY_OFFSETS,
  addDaysToCanonicalDate,
  buildUntilMorningWaitSpec,
  computeDefaultCustomUntilTarget,
  evaluateCustomDuration,
  evaluateCustomUntilTarget,
} from "./passTimeHelpers";

export interface PassTimeDrawerProps {
  worldTimestamp?: string | null;
  isBusy: boolean;
  handleInvokeNarrator: (
    mode: NarrativeMode,
    customText?: string,
    elapsedMinutes?: number,
    proseGuidance?: string | null,
    targetWorldTimestamp?: string | null
  ) => void;
  onClose: () => void;
  initialCustomOpen?: boolean;
  initialCustomMode?: "until" | "duration";
}

export const PassTimeDrawer: React.FC<PassTimeDrawerProps> = ({
  worldTimestamp = null,
  isBusy,
  handleInvokeNarrator,
  onClose,
  initialCustomOpen = false,
  initialCustomMode,
}) => {
  const clockParseable = React.useMemo(
    () => isWorldClockParseable(worldTimestamp),
    [worldTimestamp]
  );
  const untilMorningSpec = React.useMemo(
    () => buildUntilMorningWaitSpec(worldTimestamp),
    [worldTimestamp]
  );
  const untilDefaults = React.useMemo(
    () => computeDefaultCustomUntilTarget(worldTimestamp),
    [worldTimestamp]
  );

  const [customOpen, setCustomOpen] = React.useState(initialCustomOpen);
  const [customMode, setCustomMode] = React.useState<"until" | "duration">(() => {
    if (initialCustomMode === "duration") return "duration";
    if (initialCustomMode === "until" && clockParseable) return "until";
    return clockParseable ? "until" : "duration";
  });
  const [targetDate, setTargetDate] = React.useState(untilDefaults.date);
  const [targetTime, setTargetTime] = React.useState(untilDefaults.time);
  const [daysInput, setDaysInput] = React.useState("0");
  const [hoursInput, setHoursInput] = React.useState("1");
  const [minutesInput, setMinutesInput] = React.useState("0");

  React.useEffect(() => {
    setTargetDate(untilDefaults.date);
    setTargetTime(untilDefaults.time);
  }, [untilDefaults.date, untilDefaults.time]);

  React.useEffect(() => {
    if (!clockParseable && customMode === "until") {
      setCustomMode("duration");
    }
  }, [clockParseable, customMode]);

  const untilEval = React.useMemo(
    () => evaluateCustomUntilTarget(worldTimestamp, targetDate, targetTime),
    [worldTimestamp, targetDate, targetTime]
  );

  const durationEval = React.useMemo(
    () =>
      evaluateCustomDuration(
        worldTimestamp,
        Number.parseInt(daysInput || "0", 10) || 0,
        Number.parseInt(hoursInput || "0", 10) || 0,
        Number.parseInt(minutesInput || "0", 10) || 0
      ),
    [worldTimestamp, daysInput, hoursInput, minutesInput]
  );

  const submitCustomUntil = () => {
    if (isBusy || !untilEval.valid || !untilEval.targetTimestamp) return;
    handleInvokeNarrator(
      "advance",
      undefined,
      undefined,
      undefined,
      untilEval.targetTimestamp
    );
  };

  const submitCustomDuration = () => {
    if (isBusy || !durationEval.valid) return;
    handleInvokeNarrator("advance", undefined, durationEval.totalMinutes);
  };

  const handleInputKeyDown = (
    e: React.KeyboardEvent<HTMLInputElement>,
    onSubmit: () => void
  ) => {
    if (!isImeComposing(e) && e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      onSubmit();
    }
  };

  return (
    <div className="narrator-duration-picker">
      <div className="pass-time-header">
        <span className="pass-time-title">
          <Clock size={13} />
          How much in-game time should elapse without player actions?
        </span>
        <button
          type="button"
          className="btn pass-time-close-btn"
          aria-label="Close Pass Time tray"
          onClick={onClose}
        >
          <X size={12} />
        </button>
      </div>

      <div className="pass-time-presets-row">
        {PASS_TIME_DURATION_PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="btn btn-duration"
            disabled={isBusy}
            onClick={() =>
              handleInvokeNarrator(
                "advance",
                preset.customText,
                preset.elapsedMinutes
              )
            }
          >
            {preset.label}
          </button>
        ))}

        <button
          type="button"
          className="btn btn-duration"
          disabled={isBusy}
          title={untilMorningSpec.tooltip}
          onClick={() =>
            untilMorningSpec.isCanonical && untilMorningSpec.targetWorldTimestamp
              ? handleInvokeNarrator(
                  "advance",
                  undefined,
                  undefined,
                  undefined,
                  untilMorningSpec.targetWorldTimestamp
                )
              : handleInvokeNarrator(
                  "advance",
                  untilMorningSpec.customText ?? "wait until morning"
                )
          }
        >
          Until Morning
        </button>

        <button
          type="button"
          className={`btn btn-duration ${customOpen ? "btn-duration--active" : ""}`}
          aria-expanded={customOpen}
          disabled={isBusy}
          onClick={() => setCustomOpen((prev) => !prev)}
        >
          Custom…
        </button>
      </div>

      {customOpen && (
        <div className="pass-time-custom-panel">
          <div className="pass-time-custom-top">
            <div className="pass-time-mode-toggle" role="group" aria-label="Custom wait mode">
              <button
                type="button"
                className={`btn pass-time-mode-btn ${
                  customMode === "until" ? "active" : ""
                }`}
                aria-pressed={customMode === "until"}
                disabled={!clockParseable || isBusy}
                title={
                  clockParseable
                    ? "Wait until a specific date and 24-hour time"
                    : "Requires a YYYY-MM-DD HH:MM world clock"
                }
                onClick={() => setCustomMode("until")}
              >
                Until time
              </button>
              <button
                type="button"
                className={`btn pass-time-mode-btn ${
                  customMode === "duration" ? "active" : ""
                }`}
                aria-pressed={customMode === "duration"}
                disabled={isBusy}
                title="Wait for a custom number of days, hours, or minutes"
                onClick={() => setCustomMode("duration")}
              >
                Duration
              </button>
            </div>

            {customMode === "until" && clockParseable && untilDefaults.minDate && (
              <div className="pass-time-day-chips">
                {PASS_TIME_QUICK_DAY_OFFSETS.map((chip) => {
                  const chipDate = addDaysToCanonicalDate(
                    untilDefaults.minDate,
                    chip.days
                  );
                  const isActive = targetDate === chipDate;
                  return (
                    <button
                      key={chip.label}
                      type="button"
                      className={`btn pass-time-day-chip ${isActive ? "active" : ""}`}
                      disabled={isBusy || !chipDate}
                      onClick={() => setTargetDate(chipDate)}
                    >
                      {chip.label}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {customMode === "until" ? (
            <div className="pass-time-inputs-row">
              <label className="pass-time-field">
                <span>Date</span>
                <input
                  type="date"
                  aria-label="Wait target date"
                  className="field-input pass-time-input pass-time-date-input"
                  value={targetDate}
                  min={untilDefaults.minDate || undefined}
                  max={untilDefaults.maxDate || undefined}
                  disabled={isBusy || !clockParseable}
                  onChange={(e) => setTargetDate(e.target.value)}
                  onKeyDown={(e) => handleInputKeyDown(e, submitCustomUntil)}
                />
              </label>

              <label className="pass-time-field">
                <span>Time</span>
                <input
                  type="time"
                  aria-label="Wait target time"
                  className="field-input pass-time-input pass-time-time-input"
                  value={targetTime}
                  disabled={isBusy || !clockParseable}
                  onChange={(e) => setTargetTime(e.target.value)}
                  onKeyDown={(e) => handleInputKeyDown(e, submitCustomUntil)}
                />
              </label>

              <div className="pass-time-preview-wrap">
                {untilEval.valid && untilEval.previewLabel ? (
                  <span className="pass-time-preview">{untilEval.previewLabel}</span>
                ) : untilEval.error ? (
                  <span className="pass-time-error-row">
                    <span className="pass-time-error">{untilEval.error}</span>
                    {untilEval.canQuickUseTomorrow && untilEval.tomorrowDate && (
                      <button
                        type="button"
                        className="btn pass-time-fix-btn"
                        disabled={isBusy}
                        onClick={() => setTargetDate(untilEval.tomorrowDate!)}
                      >
                        Use Tomorrow
                      </button>
                    )}
                  </span>
                ) : null}
              </div>

              <button
                type="button"
                className="btn btn-amber pass-time-confirm-btn"
                disabled={isBusy || !untilEval.valid}
                onClick={submitCustomUntil}
              >
                Wait
              </button>
            </div>
          ) : (
            <div className="pass-time-inputs-row">
              <label className="pass-time-field pass-time-field--num">
                <span>Days</span>
                <input
                  type="number"
                  aria-label="Wait days"
                  className="field-input pass-time-input pass-time-num-input"
                  min={0}
                  max={30}
                  value={daysInput}
                  disabled={isBusy}
                  onChange={(e) => setDaysInput(e.target.value)}
                  onKeyDown={(e) => handleInputKeyDown(e, submitCustomDuration)}
                />
              </label>

              <label className="pass-time-field pass-time-field--num">
                <span>Hours</span>
                <input
                  type="number"
                  aria-label="Wait hours"
                  className="field-input pass-time-input pass-time-num-input"
                  min={0}
                  max={23}
                  value={hoursInput}
                  disabled={isBusy}
                  onChange={(e) => setHoursInput(e.target.value)}
                  onKeyDown={(e) => handleInputKeyDown(e, submitCustomDuration)}
                />
              </label>

              <label className="pass-time-field pass-time-field--num">
                <span>Minutes</span>
                <input
                  type="number"
                  aria-label="Wait minutes"
                  className="field-input pass-time-input pass-time-num-input"
                  min={0}
                  max={59}
                  value={minutesInput}
                  disabled={isBusy}
                  onChange={(e) => setMinutesInput(e.target.value)}
                  onKeyDown={(e) => handleInputKeyDown(e, submitCustomDuration)}
                />
              </label>

              <div className="pass-time-preview-wrap">
                {durationEval.valid && durationEval.previewLabel ? (
                  <span className="pass-time-preview">{durationEval.previewLabel}</span>
                ) : durationEval.error ? (
                  <span className="pass-time-error">{durationEval.error}</span>
                ) : null}
              </div>

              <button
                type="button"
                className="btn btn-amber pass-time-confirm-btn"
                disabled={isBusy || !durationEval.valid}
                onClick={submitCustomDuration}
              >
                Wait
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
