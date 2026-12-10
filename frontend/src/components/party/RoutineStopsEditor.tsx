import React, { useMemo, useState } from "react";
import { AlertTriangle, Clock, MapPin, Plus, Trash2 } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  RoutineEntry,
} from "../../types";
import {
  detectRoutineOverlapWarnings,
  normalizeRoutineHhmm,
} from "../../utils/movementHelpers";
import {
  ROUTINE_DAY_INITIALS,
  ROUTINE_DAY_SHORT_LABELS,
  type RoutineDaysPreset,
  daysForRoutinePreset,
  detectRoutineDaysPreset,
  findRoutineScheduleOverlaps,
  normalizeRoutineDays,
  routineEntriesOverlap,
  sortRoutineEntriesWithDays,
} from "../../utils/scheduleHelpers";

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
  secretLocationDisplay?: string;
  secretRedactedNotice?: string;
  lockSecretRowTiming?: boolean;
  hideSpeedControl?: boolean;
  onPickLocation?: (currentLocationId: string, onSelect: (locId: string) => void) => void;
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
  return locations.find((l) => l.id !== lastLoc)?.id ?? locations[0]?.id ?? "";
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
  secretLocationDisplay,
  secretRedactedNotice,
  lockSecretRowTiming = false,
  hideSpeedControl = false,
  onPickLocation,
}) => {
  const [pendingTime, setPendingTime] = useState<string>(() => suggestUnusedTime(entries));
  const [pendingLocId, setPendingLocId] = useState<string>(() =>
    suggestNextStopLoc(entries, locations, startLocationId)
  );
  const [pendingLabel, setPendingLabel] = useState<string>("");
  const [pendingDays, setPendingDays] = useState<number[] | null>(null);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const effectivePendingLocId =
    locations.some((l) => l.id === pendingLocId)
      ? pendingLocId
      : suggestNextStopLoc(entries, locations, startLocationId);

  const overlappingRows = useMemo(() => findRoutineScheduleOverlaps(entries), [entries]);
  const hasOverlaps = overlappingRows.size > 0;

  const parsedSpeed = useMemo(() => {
    const num = Number(speedInput);
    if (!Number.isFinite(num) || num <= 0) return 1.0;
    return Math.max(0.25, Math.min(10, num));
  }, [speedInput]);

  const overlapWarnings = useMemo(
    () =>
      edges.length > 0 && !hasOverlaps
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
    [edges, hasOverlaps, entries, startLocationId, parsedSpeed, bypassBlockedLinks, knownSecretLinks, locNameById]
  );

  const normalizedPendingTime = normalizeRoutineHhmm(pendingTime);
  const pendingOverlaps = Boolean(
    normalizedPendingTime &&
      entries.some((e) =>
        routineEntriesOverlap(e, {
          target_time: normalizedPendingTime,
          location_id: effectivePendingLocId,
          days_of_week: pendingDays,
        })
      )
  );
  const canAdd =
    !disabled &&
    Boolean(normalizedPendingTime) &&
    Boolean(effectivePendingLocId) &&
    !pendingOverlaps;

  const commitEntries = (next: RoutineEntry[]) => {
    const hasOverlap = findRoutineScheduleOverlaps(next).size > 0;
    onChangeEntries(hasOverlap ? next : sortRoutineEntriesWithDays(next));
  };

  const handleAdd = () => {
    if (!canAdd || !normalizedPendingTime) return;
    const next: RoutineEntry[] = [
      ...entries,
      {
        target_time: normalizedPendingTime,
        location_id: effectivePendingLocId,
        label: pendingLabel.trim() || null,
        days_of_week: normalizeRoutineDays(pendingDays),
      },
    ];
    commitEntries(next);
    setPendingTime(suggestUnusedTime(next));
    setPendingLocId(suggestNextStopLoc(next, locations, startLocationId));
    setPendingLabel("");
    setPendingDays(null);
  };

  const toggleDayInList = (current: number[] | null | undefined, dayIdx: number): number[] => {
    const base = new Set(normalizeRoutineDays(current) ?? [dayIdx]);
    if (base.has(dayIdx)) {
      if (base.size > 1) base.delete(dayIdx);
    } else {
      base.add(dayIdx);
    }
    return Array.from(base).sort((a, b) => a - b);
  };

  const pendingPreset = detectRoutineDaysPreset(pendingDays);

  return (
    <div className="routine-stops-editor" data-unit-label={unitLabel}>
      {hasSecretRedactedStops && (
        <div className="routine-notice-info" role="note">
          {secretRedactedNotice ||
            "One or more secret destinations are hidden in Player Mode; saving replaces the routine with visible stops only."}
        </div>
      )}

      {hasOverlaps && (
        <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
          Scheduled stops cannot overlap on the same HH:MM time and day of week.
        </div>
      )}

      <div className="movement-stops-list">
        {entries.map((entry, idx) => {
          const isOverlap = overlappingRows.has(idx);
          const isSecret = entry.location_id === "__secret__";
          const preset = detectRoutineDaysPreset(entry.days_of_week);
          const activeDays = new Set(normalizeRoutineDays(entry.days_of_week) ?? []);

          return (
            <div key={idx} className="routine-stop-block">
              <div className="routine-stop-row">
                <input
                  type="time"
                  aria-label={`Stop ${idx + 1} time for ${unitLabel}`}
                  className="field-input routine-time-input"
                  value={entry.target_time}
                  disabled={disabled || (lockSecretRowTiming && isSecret)}
                  onChange={(e) => {
                    const val = e.target.value;
                    onChangeEntries(entries.map((item, i) => (i === idx ? { ...item, target_time: val } : item)));
                  }}
                  onBlur={() => {
                    const normalized = entries.map((item) => {
                      const norm = normalizeRoutineHhmm(item.target_time);
                      return norm ? { ...item, target_time: norm } : item;
                    });
                    const allValid = normalized.every((e) => Boolean(normalizeRoutineHhmm(e.target_time)));
                    if (allValid && findRoutineScheduleOverlaps(normalized).size === 0) {
                      onChangeEntries(sortRoutineEntriesWithDays(normalized));
                    } else {
                      onChangeEntries(normalized);
                    }
                  }}
                  style={isOverlap ? { borderColor: "var(--accent-rose)" } : undefined}
                />

                {onPickLocation && !isSecret ? (
                  <button
                    type="button"
                    className="schedule-dest-btn"
                    disabled={disabled || locations.length === 0}
                    onClick={() =>
                      onPickLocation(entry.location_id, (locId) => {
                        commitEntries(
                          entries.map((item, i) => (i === idx ? { ...item, location_id: locId } : item))
                        );
                      })
                    }
                    title="Pick destination on map"
                  >
                    <MapPin size={11} />
                    <span>{locNameById[entry.location_id] || entry.location_id}</span>
                  </button>
                ) : (
                  <select
                    aria-label={`Stop ${idx + 1} location for ${unitLabel}`}
                    className="field-select routine-loc-select"
                    value={entry.location_id}
                    disabled={disabled || isSecret}
                    onChange={(e) => {
                      const locId = e.target.value;
                      commitEntries(
                        entries.map((item, i) => (i === idx ? { ...item, location_id: locId } : item))
                      );
                    }}
                  >
                    {(isSecret || !locations.some((loc) => loc.id === entry.location_id)) && (
                      <option value={entry.location_id} disabled>
                        {isSecret
                          ? secretLocationDisplay || "Hidden / Unrevealed Location"
                          : "Unknown / Hidden Location"}
                      </option>
                    )}
                    {locations.map((loc) => (
                      <option key={loc.id} value={loc.id}>
                        {loc.name}
                      </option>
                    ))}
                  </select>
                )}

                <input
                  type="text"
                  maxLength={120}
                  aria-label={`Stop ${idx + 1} label for ${unitLabel}`}
                  className="field-input routine-label-input"
                  placeholder={isSecret ? "Hidden in Player Mode" : "Activity (optional)"}
                  value={entry.label ?? ""}
                  disabled={disabled || isSecret}
                  onChange={(e) => {
                    const nextLabel = e.target.value;
                    onChangeEntries(
                      entries.map((item, i) => (i === idx ? { ...item, label: nextLabel || null } : item))
                    );
                  }}
                />

                <select
                  aria-label={`Stop ${idx + 1} repeat days for ${unitLabel}`}
                  className="field-select routine-days-select"
                  value={preset}
                  disabled={disabled || (lockSecretRowTiming && isSecret)}
                  onChange={(e) => {
                    const nextPreset = e.target.value as RoutineDaysPreset;
                    const nextDays = daysForRoutinePreset(nextPreset);
                    commitEntries(
                      entries.map((item, i) =>
                        i === idx ? { ...item, days_of_week: nextDays } : item
                      )
                    );
                  }}
                >
                  <option value="every_day">Every Day</option>
                  <option value="weekdays">Weekdays</option>
                  <option value="weekends">Weekends</option>
                  <option value="custom">Custom</option>
                </select>

                {(allowEmpty || entries.length > 1) && (
                  <button
                    type="button"
                    className="icon-btn-sm routine-row-remove-btn schedule-row-delete-btn"
                    disabled={disabled}
                    onClick={() => onChangeEntries(entries.filter((_, i) => i !== idx))}
                    aria-label={`Remove stop ${idx + 1}`}
                  >
                    <Trash2 size={12} />
                  </button>
                )}
              </div>

              {preset === "custom" && (
                <div className="routine-weekday-chips" role="group" aria-label={`Custom days for stop ${idx + 1}`}>
                  {ROUTINE_DAY_INITIALS.map((initial, dayIdx) => {
                    const checked = activeDays.has(dayIdx);
                    return (
                      <button
                        key={dayIdx}
                        type="button"
                        className={`routine-day-chip${checked ? " is-active" : ""}`}
                        aria-pressed={checked}
                        aria-label={`${ROUTINE_DAY_SHORT_LABELS[dayIdx]} for stop ${idx + 1}`}
                        disabled={disabled || (lockSecretRowTiming && isSecret)}
                        onClick={() => {
                          const nextDays = normalizeRoutineDays(toggleDayInList(entry.days_of_week, dayIdx));
                          commitEntries(
                            entries.map((item, i) =>
                              i === idx ? { ...item, days_of_week: nextDays } : item
                            )
                          );
                        }}
                      >
                        {initial}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="routine-add-block">
        <div className="routine-add-stop-row">
          <input
            type="time"
            aria-label={`New stop time for ${unitLabel}`}
            className="field-input routine-time-input"
            value={pendingTime}
            disabled={disabled}
            onChange={(e) => setPendingTime(e.target.value)}
          />
          {onPickLocation ? (
            <button
              type="button"
              className="schedule-dest-btn"
              disabled={disabled || locations.length === 0}
              onClick={() =>
                onPickLocation(effectivePendingLocId, (locId) => setPendingLocId(locId))
              }
              title="Pick new stop location on map"
            >
              <MapPin size={11} />
              <span>{locNameById[effectivePendingLocId] || "Pick location"}</span>
            </button>
          ) : (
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
          )}
          <input
            type="text"
            maxLength={120}
            aria-label={`New stop label for ${unitLabel}`}
            className="field-input routine-label-input"
            placeholder="Activity (optional)"
            value={pendingLabel}
            disabled={disabled}
            onChange={(e) => setPendingLabel(e.target.value)}
          />
          <select
            aria-label={`New stop repeat days for ${unitLabel}`}
            className="field-select routine-days-select"
            value={pendingPreset}
            disabled={disabled}
            onChange={(e) => setPendingDays(daysForRoutinePreset(e.target.value as RoutineDaysPreset))}
          >
            <option value="every_day">Every Day</option>
            <option value="weekdays">Weekdays</option>
            <option value="weekends">Weekends</option>
            <option value="custom">Custom</option>
          </select>
          <button
            type="button"
            className="btn btn-secondary btn-sm routine-add-stop-btn"
            disabled={!canAdd}
            onClick={handleAdd}
          >
            <Plus size={12} />
            <span>Add Stop</span>
          </button>
        </div>
        {pendingPreset === "custom" && (
          <div className="routine-weekday-chips" role="group" aria-label="Custom days for new stop">
            {ROUTINE_DAY_INITIALS.map((initial, dayIdx) => {
              const checked = (pendingDays ?? []).includes(dayIdx);
              return (
                <button
                  key={dayIdx}
                  type="button"
                  className={`routine-day-chip${checked ? " is-active" : ""}`}
                  aria-pressed={checked}
                  aria-label={`${ROUTINE_DAY_SHORT_LABELS[dayIdx]} for new stop`}
                  disabled={disabled}
                  onClick={() => setPendingDays((prev) => toggleDayInList(prev, dayIdx))}
                >
                  {initial}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {pendingOverlaps && (
        <div style={{ fontSize: "0.7rem", color: "var(--accent-amber)" }}>
          <Clock size={10} style={{ verticalAlign: "middle", marginRight: 4 }} />
          {normalizedPendingTime} overlaps an existing weekday assignment in this schedule.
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

      {!hideSpeedControl && (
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
      )}
    </div>
  );
};
