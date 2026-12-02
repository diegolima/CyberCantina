import React, { useMemo, useState } from "react";
import { AlertTriangle, Clock, Plus, X } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  RoutineEntry,
} from "../../types";
import {
  detectRoutineOverlapWarnings,
  hasDuplicateRoutineTimes,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";

export interface RoutineStopsEditorProps {
  unitLabel: string;
  entries: RoutineEntry[];
  speedInput: string;
  onChangeEntries: (next: RoutineEntry[]) => void;
  onChangeSpeed: (raw: string) => void;
  onBlurSpeed?: () => void;
  locations: LocationNode[];
  edges?: LocationEdge[];
  startLocationId?: string;
  bypassBlockedLinks?: MovementLinkOverride[];
  knownSecretLinks?: MovementLinkOverride[];
  disabled?: boolean;
  allowEmpty?: boolean;
  hasSecretRedactedStops?: boolean;
}

const DEFAULT_SLOT_CANDIDATES = ["08:00", "12:00", "18:00", "21:00", "09:00", "15:00"];

function suggestUnusedTime(entries: RoutineEntry[]): string {
  const used = new Set(
    entries.map((e) => normalizeRoutineHhmm(e.target_time)).filter(Boolean) as string[]
  );
  for (const cand of DEFAULT_SLOT_CANDIDATES) {
    if (!used.has(cand)) return cand;
  }
  for (let h = 0; h < 24; h++) {
    const slot = `${String(h).padStart(2, "0")}:00`;
    if (!used.has(slot)) return slot;
  }
  return "10:00";
}

function suggestNextStopLoc(entries: RoutineEntry[], locations: LocationNode[], startId?: string): string {
  const lastLoc = entries[entries.length - 1]?.location_id ?? startId;
  return (
    locations.find((l) => l.id !== lastLoc)?.id ??
    locations[0]?.id ??
    ""
  );
}

export const RoutineStopsEditor: React.FC<RoutineStopsEditorProps> = ({
  unitLabel,
  entries,
  speedInput,
  onChangeEntries,
  onChangeSpeed,
  onBlurSpeed,
  locations,
  edges = [],
  startLocationId,
  bypassBlockedLinks = [],
  knownSecretLinks = [],
  disabled = false,
  allowEmpty = false,
  hasSecretRedactedStops = false,
}) => {
  const [pendingTime, setPendingTime] = useState<string>(() => suggestUnusedTime(entries));
  const [pendingLocId, setPendingLocId] = useState<string>(() =>
    suggestNextStopLoc(entries, locations, startLocationId)
  );
  const [pendingLabel, setPendingLabel] = useState<string>("");

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const effectivePendingLocId =
    locations.some((l) => l.id === pendingLocId)
      ? pendingLocId
      : suggestNextStopLoc(entries, locations, startLocationId);

  const dupTimes = useMemo(() => hasDuplicateRoutineTimes(entries), [entries]);
  const parsedSpeed = useMemo(() => {
    const num = Number(speedInput);
    if (!Number.isFinite(num) || num <= 0) return 1.0;
    return Math.max(0.25, Math.min(10, num));
  }, [speedInput]);

  const overlapWarnings = useMemo(
    () =>
      edges.length > 0 && !dupTimes
        ? detectRoutineOverlapWarnings({
            entries,
            startLocationId,
            edges,
            unitSpeedModifier: parsedSpeed,
            bypassBlockedLinks,
            knownSecretLinks,
            locNameById,
          })
        : [],
    [edges, dupTimes, entries, startLocationId, parsedSpeed, bypassBlockedLinks, knownSecretLinks, locNameById]
  );

  const normalizedPendingTime = normalizeRoutineHhmm(pendingTime);
  const pendingTimeTaken = Boolean(
    normalizedPendingTime &&
      entries.some((e) => normalizeRoutineHhmm(e.target_time) === normalizedPendingTime)
  );
  const canAdd =
    !disabled &&
    Boolean(normalizedPendingTime) &&
    Boolean(effectivePendingLocId) &&
    !pendingTimeTaken;

  const commitEntries = (next: RoutineEntry[]) => {
    const sorted = hasDuplicateRoutineTimes(next) ? next : sortRoutineEntries(next);
    onChangeEntries(sorted);
  };

  const handleAdd = () => {
    if (!canAdd || !normalizedPendingTime) return;
    const next: RoutineEntry[] = [
      ...entries,
      {
        target_time: normalizedPendingTime,
        location_id: effectivePendingLocId,
        label: pendingLabel.trim() || null,
      },
    ];
    commitEntries(next);
    setPendingTime(suggestUnusedTime(next));
    setPendingLocId(suggestNextStopLoc(next, locations, startLocationId));
    setPendingLabel("");
  };

  return (
    <div className="routine-stops-editor" data-unit-label={unitLabel}>
      {hasSecretRedactedStops && (
        <div className="routine-notice-info" role="note">
          One or more secret destinations are hidden in Player Mode; saving replaces the routine
          with visible stops only.
        </div>
      )}

      {dupTimes && (
        <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
          Each scheduled stop must have a unique time (HH:MM).
        </div>
      )}

      <div className="movement-stops-list">
        {entries.map((entry, idx) => {
          const myNorm = normalizeRoutineHhmm(entry.target_time);
          const dupCount = myNorm
            ? entries.filter((other) => normalizeRoutineHhmm(other.target_time) === myNorm).length
            : 0;
          return (
            <div key={idx} className="routine-stop-row">
              <input
                type="time"
                aria-label={`Stop ${idx + 1} time for ${unitLabel}`}
                className="field-input routine-time-input"
                value={entry.target_time}
                disabled={disabled}
                onChange={(e) => {
                  const val = e.target.value;
                  const next = entries.map((item, i) =>
                    i === idx ? { ...item, target_time: val } : item
                  );
                  onChangeEntries(next);
                }}
                onBlur={() => {
                  const normalized = entries.map((item) => {
                    const norm = normalizeRoutineHhmm(item.target_time);
                    return norm ? { ...item, target_time: norm } : item;
                  });
                  if (!hasDuplicateRoutineTimes(normalized) && normalized.every((e) => Boolean(normalizeRoutineHhmm(e.target_time)))) {
                    onChangeEntries(sortRoutineEntries(normalized));
                  } else {
                    onChangeEntries(normalized);
                  }
                }}
                style={dupCount > 1 ? { borderColor: "var(--accent-rose)" } : undefined}
              />
              <select
                aria-label={`Stop ${idx + 1} location for ${unitLabel}`}
                className="field-select routine-loc-select"
                value={entry.location_id}
                disabled={disabled}
                onChange={(e) => {
                  const locId = e.target.value;
                  commitEntries(
                    entries.map((item, i) =>
                      i === idx ? { ...item, location_id: locId } : item
                    )
                  );
                }}
              >
                {(entry.location_id === "__secret__" ||
                  !locations.some((loc) => loc.id === entry.location_id)) && (
                  <option value={entry.location_id} disabled>
                    {entry.location_id === "__secret__"
                      ? "Hidden / Unrevealed Location"
                      : "Unknown / Hidden Location"}
                  </option>
                )}
                {locations.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
              <input
                type="text"
                maxLength={120}
                aria-label={`Stop ${idx + 1} label for ${unitLabel}`}
                className="field-input routine-label-input"
                placeholder={
                  entry.location_id === "__secret__"
                    ? "Hidden in Player Mode"
                    : "Activity (optional)"
                }
                value={entry.label ?? ""}
                disabled={disabled || entry.location_id === "__secret__"}
                onChange={(e) => {
                  const nextLabel = e.target.value;
                  onChangeEntries(
                    entries.map((item, i) =>
                      i === idx ? { ...item, label: nextLabel || null } : item
                    )
                  );
                }}
              />
              {(allowEmpty || entries.length > 1) && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={disabled}
                  onClick={() =>
                    onChangeEntries(entries.filter((_, i) => i !== idx))
                  }
                  aria-label={`Remove stop ${idx + 1}`}
                  style={{ padding: "3px 5px" }}
                >
                  <X size={11} />
                </button>
              )}
            </div>
          );
        })}
      </div>

      <div className="routine-add-stop-row">
        <input
          type="time"
          aria-label={`New stop time for ${unitLabel}`}
          className="field-input routine-time-input"
          value={pendingTime}
          disabled={disabled}
          onChange={(e) => setPendingTime(e.target.value)}
        />
        <select
          aria-label={`New stop location for ${unitLabel}`}
          className="field-select routine-loc-select"
          value={effectivePendingLocId}
          disabled={disabled || locations.length === 0}
          onChange={(e) => setPendingLocId(e.target.value)}
        >
          {locations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.name}
            </option>
          ))}
        </select>
        <input
          type="text"
          maxLength={120}
          aria-label={`New stop label for ${unitLabel}`}
          className="field-input routine-label-input"
          placeholder="Label (optional)"
          value={pendingLabel}
          disabled={disabled}
          onChange={(e) => setPendingLabel(e.target.value)}
        />
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!canAdd}
          onClick={handleAdd}
          style={{ fontSize: "0.73rem", padding: "4px 8px", whiteSpace: "nowrap" }}
        >
          <Plus size={12} />
          <span>Add Stop</span>
        </button>
      </div>
      {pendingTimeTaken && (
        <div style={{ fontSize: "0.7rem", color: "var(--accent-amber)" }}>
          <Clock size={10} style={{ verticalAlign: "middle", marginRight: 4 }} />
          {normalizedPendingTime} is already used in this schedule.
        </div>
      )}

      {overlapWarnings.length > 0 && (
        <div className="routine-overlap-warning" role="status">
          <AlertTriangle size={12} style={{ flexShrink: 0, marginTop: 1 }} />
          <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
            {overlapWarnings.map((w, i) => (
              <span key={i}>{w}</span>
            ))}
          </div>
        </div>
      )}

      <div className="movement-controls-grid">
        <label className="movement-number-label">
          <span>Speed (×):</span>
          <input
            type="number"
            min={0.25}
            max={10}
            step={0.25}
            className="field-input"
            value={speedInput}
            disabled={disabled}
            onChange={(e) => onChangeSpeed(e.target.value)}
            onBlur={onBlurSpeed}
            style={{ width: 64, fontSize: "0.74rem", padding: "3px 6px" }}
          />
        </label>
      </div>
    </div>
  );
};
