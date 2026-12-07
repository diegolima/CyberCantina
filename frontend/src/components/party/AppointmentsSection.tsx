import React from "react";
import { CalendarCheck, Lock, MapPin, Plus, Trash2 } from "lucide-react";
import type { AppointmentEntry, LocationNode } from "../../types";
import { isSecretRoutineLocationId } from "../../utils/movementHelpers";
import {
  APPOINTMENT_GRACE_PRESETS,
  APPOINTMENT_LINGER_PRESETS,
  DEFAULT_APPOINTMENT_GRACE_MINUTES,
  DEFAULT_APPOINTMENT_LINGER_MINUTES,
  MAX_APPOINTMENTS_PER_UNIT,
  QUICK_DATE_OFFSETS,
  addDaysToWorldDate,
  findDuplicateAppointmentIndexes,
  findPastAppointmentIndexes,
  formatAppointmentStatusLabel,
  formatDurationCompact,
  getAppointmentValidationError,
  joinAppointmentTimestamp,
  splitAppointmentTimestamp,
  suggestDefaultAppointmentTimestamp,
} from "../../utils/appointmentHelpers";

export interface AppointmentsSectionProps {
  unitLabel: string;
  appointments: AppointmentEntry[];
  activeAppointmentId?: string | null;
  worldTimestamp?: string | null;
  clockParseable: boolean;
  locations: LocationNode[];
  isLocked?: boolean;
  draftMode?: boolean;
  compact?: boolean;
  hasSecretRedacted?: boolean;
  onChangeAppointments: (next: AppointmentEntry[]) => void;
  onClearAppointments?: () => void;
  onPickLocation?: (initialLocId: string, onSelect: (locId: string) => void) => void;
}

export const AppointmentsSection: React.FC<AppointmentsSectionProps> = ({
  unitLabel,
  appointments,
  activeAppointmentId = null,
  worldTimestamp = null,
  clockParseable,
  locations,
  isLocked = false,
  draftMode = false,
  compact = false,
  hasSecretRedacted = false,
  onChangeAppointments,
  onClearAppointments,
  onPickLocation,
}) => {
  const duplicateIndexes = findDuplicateAppointmentIndexes(appointments);
  const pastIndexes = draftMode
    ? new Set<number>()
    : findPastAppointmentIndexes(appointments, worldTimestamp);
  const validationError = getAppointmentValidationError(appointments, worldTimestamp, draftMode);

  const handleAdd = () => {
    if (isLocked || !clockParseable || locations.length === 0) return;
    if (appointments.length >= MAX_APPOINTMENTS_PER_UNIT) return;
    const defaultTs = suggestDefaultAppointmentTimestamp(worldTimestamp, appointments);
    const nextEntry: AppointmentEntry = {
      id: `appt_${Date.now().toString(36)}_${appointments.length + 1}`,
      scheduled_arrival_at: defaultTs,
      location_id: locations[0].id,
      label: null,
      linger_minutes: DEFAULT_APPOINTMENT_LINGER_MINUTES,
      grace_minutes: DEFAULT_APPOINTMENT_GRACE_MINUTES,
      arrived_at: null,
    };
    onChangeAppointments([...appointments, nextEntry]);
  };

  const updateRow = (idx: number, patch: Partial<AppointmentEntry>) => {
    onChangeAppointments(
      appointments.map((row, i) => (i === idx ? { ...row, ...patch, arrived_at: null } : row))
    );
  };

  const removeRow = (idx: number) => {
    onChangeAppointments(appointments.filter((_, i) => i !== idx));
  };

  return (
    <section
      className={`schedule-section appointments-section${compact ? " appointments-section--compact" : ""}`}
      aria-label={`Appointments for ${unitLabel}`}
    >
      <div className="schedule-section-header">
        <div className="schedule-section-title-group">
          <CalendarCheck size={14} />
          <h4>Appointments</h4>
          <span className="schedule-section-subtitle">
            {clockParseable
              ? "One-time dated commitments · interrupts Routine when due"
              : "Requires a YYYY-MM-DD HH:MM world clock"}
          </span>
        </div>
        <div className="schedule-section-actions">
          {clockParseable && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={
                isLocked ||
                locations.length === 0 ||
                appointments.length >= MAX_APPOINTMENTS_PER_UNIT
              }
              onClick={handleAdd}
            >
              <Plus size={12} />
              <span>+ New</span>
            </button>
          )}
          {appointments.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-danger-subtle"
              disabled={isLocked}
              onClick={() => {
                if (onClearAppointments) {
                  onClearAppointments();
                } else {
                  onChangeAppointments([]);
                }
              }}
            >
              <Trash2 size={11} />
              <span>Clear Appointments</span>
            </button>
          )}
        </div>
      </div>

      {!clockParseable ? (
        <p className="muted" style={{ margin: "4px 0 0", fontSize: "0.75rem" }}>
          Dated appointments are disabled on custom non-timestamp calendars.
        </p>
      ) : (
        <>
          {hasSecretRedacted && (
            <div className="appointments-secret-note" role="status">
              <Lock size={12} />
              <span>
                Hidden secret appointments exist in Player Mode and remain preserved unless you clear all appointments.
              </span>
            </div>
          )}

          {appointments.length === 0 ? (
            <p className="muted" style={{ margin: "2px 0 0", fontSize: "0.75rem" }}>
              No upcoming appointments scheduled.
            </p>
          ) : (
            <div className="appointments-list">
              {appointments.map((appt, idx) => {
                const isSecret = isSecretRoutineLocationId(appt.location_id);
                if (isSecret) {
                  return (
                    <div key={appt.id || `secret-${idx}`} className="appointment-row appointment-row--secret">
                      <span className="appointment-secret-pill">
                        <Lock size={11} />
                        <span>Secret Venue · {appt.scheduled_arrival_at}</span>
                      </span>
                      <span className="appointment-status-pill appointment-status-pill--upcoming">
                        Hidden in Player Mode
                      </span>
                    </div>
                  );
                }

                const { date, time } = splitAppointmentTimestamp(appt.scheduled_arrival_at);
                const isDupe = duplicateIndexes.has(idx);
                const isPast = pastIndexes.has(idx);
                const statusInfo = formatAppointmentStatusLabel(
                  appt,
                  worldTimestamp,
                  activeAppointmentId
                );
                const lingerVal = appt.linger_minutes ?? DEFAULT_APPOINTMENT_LINGER_MINUTES;
                const graceVal = appt.grace_minutes ?? DEFAULT_APPOINTMENT_GRACE_MINUTES;

                return (
                  <div
                    key={appt.id || `appt-${idx}`}
                    className={`appointment-row${isDupe || isPast ? " appointment-row--invalid" : ""}`}
                  >
                    <div className="appointment-row-top">
                      {!draftMode && (
                        <div className="appointment-quick-dates" role="group" aria-label="Quick date offsets">
                          {QUICK_DATE_OFFSETS.map((q) => {
                            const targetDate = addDaysToWorldDate(worldTimestamp, q.days);
                            if (!targetDate) return null;
                            return (
                              <button
                                key={q.label}
                                type="button"
                                className={`appointment-quick-date-btn${
                                  date === targetDate ? " appointment-quick-date-btn--active" : ""
                                }`}
                                disabled={isLocked}
                                onClick={() =>
                                  updateRow(idx, {
                                    scheduled_arrival_at: joinAppointmentTimestamp(targetDate, time),
                                  })
                                }
                              >
                                {q.label}
                              </button>
                            );
                          })}
                        </div>
                      )}

                      <input
                        type="date"
                        aria-label={`Appointment ${idx + 1} date`}
                        className="field-input appointment-date-input"
                        value={date}
                        disabled={isLocked}
                        onChange={(e) =>
                          updateRow(idx, {
                            scheduled_arrival_at: joinAppointmentTimestamp(e.target.value, time),
                          })
                        }
                      />
                      <input
                        type="time"
                        aria-label={`Appointment ${idx + 1} time`}
                        className="field-input appointment-time-input"
                        value={time}
                        disabled={isLocked}
                        onChange={(e) =>
                          updateRow(idx, {
                            scheduled_arrival_at: joinAppointmentTimestamp(date, e.target.value),
                          })
                        }
                      />

                      <div className="appointment-location-wrap">
                        <select
                          aria-label={`Appointment ${idx + 1} location`}
                          className="field-select appointment-location-select"
                          value={appt.location_id}
                          disabled={isLocked}
                          onChange={(e) => updateRow(idx, { location_id: e.target.value })}
                        >
                          {!locations.some((l) => l.id === appt.location_id) && appt.location_id && (
                            <option value={appt.location_id}>{appt.location_id}</option>
                          )}
                          {locations.map((loc) => (
                            <option key={loc.id} value={loc.id}>
                              {loc.name}
                            </option>
                          ))}
                        </select>
                        {onPickLocation && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm appointment-map-pick-btn"
                            title="Pick location on map"
                            aria-label={`Pick location on map for appointment ${idx + 1}`}
                            disabled={isLocked || locations.length === 0}
                            onClick={() =>
                              onPickLocation(appt.location_id || locations[0]?.id || "", (locId) =>
                                updateRow(idx, { location_id: locId })
                              )
                            }
                          >
                            <MapPin size={12} />
                          </button>
                        )}
                      </div>

                      <span
                        className={`appointment-status-pill appointment-status-pill--${
                          isDupe || isPast ? "overdue" : statusInfo.tone
                        }`}
                      >
                        {isDupe ? "Duplicate time" : isPast ? "Past time" : statusInfo.label}
                      </span>

                      <button
                        type="button"
                        className="btn btn-secondary btn-sm appointment-delete-btn"
                        aria-label={`Delete appointment ${idx + 1}`}
                        disabled={isLocked}
                        onClick={() => removeRow(idx)}
                      >
                        <Trash2 size={11} />
                      </button>
                    </div>

                    <div className="appointment-row-bottom">
                      <input
                        type="text"
                        aria-label={`Appointment ${idx + 1} activity`}
                        className="field-input appointment-label-input"
                        placeholder="Activity / purpose (optional)"
                        maxLength={120}
                        value={appt.label ?? ""}
                        disabled={isLocked}
                        onChange={(e) => updateRow(idx, { label: e.target.value || null })}
                      />
                      <label className="appointment-inline-select">
                        <span>Linger</span>
                        <select
                          aria-label={`Appointment ${idx + 1} linger`}
                          className="field-select"
                          value={String(lingerVal)}
                          disabled={isLocked}
                          onChange={(e) =>
                            updateRow(idx, { linger_minutes: Number(e.target.value) || 0 })
                          }
                        >
                          {Array.from(new Set([...APPOINTMENT_LINGER_PRESETS.map((p) => p.minutes), lingerVal]))
                            .sort((a, b) => a - b)
                            .map((m) => (
                              <option key={m} value={String(m)}>
                                {formatDurationCompact(m)}
                              </option>
                            ))}
                        </select>
                      </label>
                      <label className="appointment-inline-select">
                        <span>Miss after</span>
                        <select
                          aria-label={`Appointment ${idx + 1} grace`}
                          className="field-select"
                          value={String(graceVal)}
                          disabled={isLocked}
                          onChange={(e) =>
                            updateRow(idx, { grace_minutes: Number(e.target.value) || 60 })
                          }
                        >
                          {Array.from(new Set([...APPOINTMENT_GRACE_PRESETS.map((p) => p.minutes), graceVal]))
                            .sort((a, b) => a - b)
                            .map((m) => (
                              <option key={m} value={String(m)}>
                                {formatDurationCompact(m)}
                              </option>
                            ))}
                        </select>
                      </label>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {validationError && (
            <div className="appointment-validation-error" role="alert">
              {validationError}
            </div>
          )}
        </>
      )}
    </section>
  );
};
