import React, { useMemo, useState } from "react";
import { CalendarCheck, Lock, MapPin, Plus, SlidersHorizontal, Trash2 } from "lucide-react";
import type {
  AppointmentEntry,
  CharacterRecord,
  LocationNode,
  PartyRecord,
} from "../../types";
import {
  findOverlappingAppointmentIndexes,
  hasAnyNpcOrPartyAttendee,
  isAppointmentOngoing,
} from "../../utils/appointmentAttendeeHelpers";
import { isSecretRoutineLocationId } from "../../utils/movementHelpers";
import { isImeComposing } from "../../utils/keyboard";
import {
  DEFAULT_APPOINTMENT_GRACE_MINUTES,
  DEFAULT_APPOINTMENT_LINGER_MINUTES,
  MAX_APPOINTMENT_GRACE_MINUTES,
  MAX_APPOINTMENT_LINGER_MINUTES,
  MAX_APPOINTMENTS_PER_UNIT,
  MIN_APPOINTMENT_GRACE_MINUTES,
  QUICK_DATE_OFFSETS,
  addDaysToWorldDate,
  applyAppointmentRowPatch,
  computeAppointmentEndTime,
  computeLingerFromTimeRange,
  findDuplicateAppointmentIndexes,
  findPastAppointmentIndexes,
  formatAppointmentStatusLabel,
  getAppointmentValidationError,
  joinAppointmentTimestamp,
  resolveGraceDraftChange,
  resolveGraceDraftCommit,
  splitAppointmentTimestamp,
  suggestDefaultAppointmentTimestamp,
} from "../../utils/appointmentHelpers";

import type { EligibleAppointmentSource } from "../../utils/scheduleImportHelpers";
import { AppointmentAttendeesPicker } from "./AppointmentAttendeesPicker";
import { ScheduleImportPopover } from "./ScheduleImportPopover";

export interface AppointmentsSectionProps {
  unitKind?: "party" | "solo";
  unitId?: string;
  unitLabel: string;
  appointments: AppointmentEntry[];
  activeAppointmentId?: string | null;
  worldTimestamp?: string | null;
  clockParseable: boolean;
  locations: LocationNode[];
  participants?: readonly CharacterRecord[];
  parties?: readonly PartyRecord[];
  personaName?: string | null;
  mirrorToAttendees?: boolean;
  isLocked?: boolean;
  draftMode?: boolean;
  compact?: boolean;
  hasSecretRedacted?: boolean;
  endingAppointmentId?: string | null;
  importSources?: readonly EligibleAppointmentSource[];
  totalImportableCount?: number;
  onImportAppointment?: (
    source: EligibleAppointmentSource,
    appointmentId?: string
  ) => void;
  onChangeAppointments: (next: AppointmentEntry[]) => void;
  onToggleMirrorToAttendees?: (next: boolean) => void;
  onEndAppointmentNow?: (appointmentId: string) => void | Promise<void>;
  onClearAppointments?: () => void;
  onPickLocation?: (initialLocId: string, onSelect: (locId: string) => void) => void;
}

export const AppointmentsSection: React.FC<AppointmentsSectionProps> = ({
  unitKind = "solo",
  unitId = "",
  unitLabel,
  appointments,
  activeAppointmentId = null,
  worldTimestamp = null,
  clockParseable,
  locations,
  participants = [],
  parties = [],
  personaName = null,
  mirrorToAttendees = true,
  isLocked = false,
  draftMode = false,
  compact = false,
  hasSecretRedacted = false,
  endingAppointmentId = null,
  importSources = [],
  totalImportableCount = 0,
  onImportAppointment,
  onChangeAppointments,
  onToggleMirrorToAttendees,
  onEndAppointmentNow,
  onClearAppointments,
  onPickLocation,
}) => {
  const [importOpen, setImportOpen] = useState(false);
  const [confirmEndRowKey, setConfirmEndRowKey] = useState<string | null>(null);
  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const [expandedAdvancedIds, setExpandedAdvancedIds] = useState<Record<string, boolean>>({});
  const [graceDrafts, setGraceDrafts] = useState<Record<string, string>>({});
  const duplicateIndexes = findDuplicateAppointmentIndexes(appointments);
  const overlapIndexes = findOverlappingAppointmentIndexes(appointments);
  const pastIndexes = draftMode
    ? new Set<number>()
    : findPastAppointmentIndexes(appointments, worldTimestamp);
  const validationError = getAppointmentValidationError(appointments, worldTimestamp, draftMode);
  const showMirrorToggle =
    Boolean(onToggleMirrorToAttendees) && hasAnyNpcOrPartyAttendee(appointments);

  const toggleRowAdvanced = (rowKey: string) => {
    setExpandedAdvancedIds((prev) => ({ ...prev, [rowKey]: !prev[rowKey] }));
  };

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
      appointments.map((row, i) => (i === idx ? applyAppointmentRowPatch(row, patch) : row))
    );
  };

  const removeRow = (idx: number) => {
    const removed = appointments[idx];
    const rowKey = removed?.id || `appt-${idx}`;
    setExpandedAdvancedIds((prev) => {
      if (!(rowKey in prev)) return prev;
      const next = { ...prev };
      delete next[rowKey];
      return next;
    });
    setGraceDrafts((prev) => {
      if (!(rowKey in prev)) return prev;
      const next = { ...prev };
      delete next[rowKey];
      return next;
    });
    onChangeAppointments(appointments.filter((_, i) => i !== idx));
  };

  const canShowImport =
    clockParseable &&
    appointments.length < MAX_APPOINTMENTS_PER_UNIT &&
    totalImportableCount > 0 &&
    importSources.length > 0 &&
    Boolean(onImportAppointment);

  return (
    <section
      className={`schedule-section appointments-section${
        compact ? " appointments-section--compact" : ""
      }${importOpen ? " has-active-popover" : ""}`}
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
              <span>New</span>
            </button>
          )}
          {canShowImport && (
            <ScheduleImportPopover
              category="appointments"
              disabled={isLocked}
              appointmentSources={importSources}
              onOpenChange={setImportOpen}
              onSelectAppointment={onImportAppointment}
            />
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
                      {appt.meeting_with_hidden && (
                        <span className="appointment-attendees-hidden-badge">
                          <Lock size={11} aria-hidden="true" />
                          <span>Attendees hidden in Player Mode</span>
                        </span>
                      )}
                      <span className="appointment-status-pill appointment-status-pill--upcoming">
                        Hidden in Player Mode
                      </span>
                    </div>
                  );
                }

                const { date, time } = splitAppointmentTimestamp(appt.scheduled_arrival_at);
                const isOngoing = isAppointmentOngoing(appt);
                const isEnded = Boolean(appt.end_requested_at);
                const rowFieldsLocked = isLocked || isOngoing;
                const isDupe = !isOngoing && !isEnded && duplicateIndexes.has(idx);
                const isOverlap = !isOngoing && !isEnded && overlapIndexes.has(idx);
                const isPast = !isOngoing && !isEnded && pastIndexes.has(idx);
                const statusInfo = formatAppointmentStatusLabel(
                  appt,
                  worldTimestamp,
                  activeAppointmentId
                );
                const lingerVal = appt.linger_minutes ?? DEFAULT_APPOINTMENT_LINGER_MINUTES;
                const is24hLinger = lingerVal === MAX_APPOINTMENT_LINGER_MINUTES;
                const graceVal = appt.grace_minutes ?? DEFAULT_APPOINTMENT_GRACE_MINUTES;
                const rowKey = appt.id || `appt-${idx}`;
                const isAdvOpen = Boolean(expandedAdvancedIds[rowKey]);
                const { endTime, crossesMidnight } = computeAppointmentEndTime(time, lingerVal);
                const isConfirmingEnd = confirmEndRowKey === rowKey;

                return (
                  <div
                    key={rowKey}
                    className={`appointment-row${isDupe || isOverlap || isPast ? " appointment-row--invalid" : ""}${isOngoing ? " appointment-row--ongoing" : ""}`}
                  >
                    <div className="appointment-row-top">
                      <input
                        type="date"
                        aria-label={`Appointment ${idx + 1} date`}
                        className="field-input appointment-date-input"
                        value={date}
                        disabled={rowFieldsLocked}
                        onChange={(e) =>
                          updateRow(idx, {
                            scheduled_arrival_at: joinAppointmentTimestamp(e.target.value, time),
                          })
                        }
                      />

                      <div className="appointment-time-range">
                        <input
                          type="time"
                          aria-label={`Appointment ${idx + 1} start time`}
                          title="Start time"
                          className="field-input appointment-time-input"
                          value={time}
                          disabled={rowFieldsLocked}
                          onChange={(e) =>
                            updateRow(idx, {
                              scheduled_arrival_at: joinAppointmentTimestamp(date, e.target.value),
                            })
                          }
                        />
                        <span className="appointment-time-sep" aria-hidden="true">
                          –
                        </span>
                        <input
                          type="time"
                          aria-label={`Appointment ${idx + 1} end time`}
                          title={is24hLinger ? "24h linger active (disable 24h linger to set custom end time)" : "End time"}
                          className="field-input appointment-time-input"
                          value={endTime}
                          disabled={rowFieldsLocked || is24hLinger}
                          onChange={(e) => {
                            const nextLinger = computeLingerFromTimeRange(time, e.target.value);
                            if (nextLinger !== null) {
                              updateRow(idx, { linger_minutes: nextLinger });
                            }
                          }}
                        />
                        {crossesMidnight && (
                          <span
                            className="appointment-next-day-badge"
                            title="Ends the following day"
                          >
                            +1d
                          </span>
                        )}
                      </div>

                      {onPickLocation ? (
                        <button
                          type="button"
                          className="schedule-dest-btn appointment-location-btn"
                          aria-label={`Appointment ${idx + 1} location`}
                          title="Pick destination on map"
                          disabled={rowFieldsLocked || locations.length === 0}
                          onClick={() =>
                            onPickLocation(appt.location_id || locations[0]?.id || "", (locId) =>
                              updateRow(idx, { location_id: locId })
                            )
                          }
                        >
                          <MapPin size={11} />
                          <span>{locNameById[appt.location_id] || appt.location_id}</span>
                        </button>
                      ) : (
                        <select
                          aria-label={`Appointment ${idx + 1} location`}
                          className="field-select appointment-location-select"
                          value={appt.location_id}
                          disabled={rowFieldsLocked}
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
                      )}

                      <span
                        className={`appointment-status-pill appointment-status-pill--${
                          isDupe || isOverlap || isPast ? "overdue" : statusInfo.tone
                        }`}
                      >
                        {isDupe
                          ? "Duplicate time"
                          : isOverlap
                          ? "Overlaps"
                          : isPast
                          ? "Past time"
                          : statusInfo.label}
                      </span>

                      <div className="appointment-row-actions">
                        {isOngoing && !isEnded && (
                          <button
                            type="button"
                            className="btn btn-sm btn-amber appointment-end-now-btn"
                            disabled={isLocked || endingAppointmentId === appt.id}
                            title="End this meeting immediately while preserving any underlying Route or Routine"
                            onClick={() => {
                              if (onEndAppointmentNow && appt.id) {
                                void onEndAppointmentNow(appt.id);
                              } else {
                                updateRow(idx, {
                                  end_requested_at: worldTimestamp || "now",
                                  end_request_reason: "manual_end",
                                });
                              }
                            }}
                          >
                            End now
                          </button>
                        )}
                        <button
                          type="button"
                          className={`icon-btn-sm appointment-advanced-toggle-btn${
                            isAdvOpen ? " appointment-advanced-toggle-btn--active" : ""
                          }`}
                          aria-expanded={isAdvOpen}
                          aria-label={`Appointment ${idx + 1} advanced options`}
                          title="Grace period & 24h linger options"
                          onClick={() => toggleRowAdvanced(rowKey)}
                        >
                          <SlidersHorizontal size={12} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn-sm schedule-row-delete-btn appointment-delete-btn"
                          aria-label={`Delete appointment ${idx + 1}`}
                          title={
                            isOngoing && !isEnded
                              ? "End this active meeting"
                              : appt.group_id
                              ? "Linked meeting — deleting affects all mirrored schedules"
                              : "Delete appointment"
                          }
                          disabled={isLocked}
                          onClick={() => {
                            if (isOngoing && !isEnded) {
                              setConfirmEndRowKey(rowKey);
                            } else {
                              removeRow(idx);
                            }
                          }}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>

                    {isOngoing && (
                      <div className="appointment-locked-notice">
                        <Lock size={11} aria-hidden="true" />
                        <span>Ongoing meeting — time, venue, attendees, duration, and grace are locked (label editable).</span>
                      </div>
                    )}

                    {isConfirmingEnd && (
                      <div className="appointment-end-confirm" role="alertdialog" aria-label="Confirm end ongoing meeting">
                        <span>End this meeting now?{appt.group_id ? " (Also ends linked attendees' copies.)" : ""}</span>
                        <div className="appointment-end-confirm-actions">
                          <button
                            type="button"
                            className="btn btn-sm btn-secondary"
                            onClick={() => setConfirmEndRowKey(null)}
                          >
                            Keep running
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-amber"
                            onClick={() => {
                              setConfirmEndRowKey(null);
                              if (onEndAppointmentNow && appt.id) {
                                void onEndAppointmentNow(appt.id);
                              } else {
                                updateRow(idx, {
                                  end_requested_at: worldTimestamp || "now",
                                  end_request_reason: "manual_end",
                                });
                              }
                            }}
                          >
                            End meeting
                          </button>
                        </div>
                      </div>
                    )}

                    {isAdvOpen && (
                      <div className="appointment-row-advanced">
                        <label className="appointment-grace-field">
                          <span>Grace (min)</span>
                          <input
                            type="number"
                            aria-label={`Appointment ${idx + 1} grace minutes`}
                            className="field-input appointment-grace-input"
                            min={MIN_APPOINTMENT_GRACE_MINUTES}
                            max={MAX_APPOINTMENT_GRACE_MINUTES}
                            step={5}
                            value={graceDrafts[rowKey] ?? String(graceVal)}
                            disabled={rowFieldsLocked}
                            onChange={(e) => {
                              const { draft, committedMinutes } = resolveGraceDraftChange(
                                e.target.value
                              );
                              setGraceDrafts((prev) => ({ ...prev, [rowKey]: draft }));
                              if (committedMinutes !== null && committedMinutes !== graceVal) {
                                updateRow(idx, { grace_minutes: committedMinutes });
                              }
                            }}
                            onBlur={(e) => {
                              const committed = resolveGraceDraftCommit(e.target.value, graceVal);
                              setGraceDrafts((prev) => {
                                if (!(rowKey in prev)) return prev;
                                const next = { ...prev };
                                delete next[rowKey];
                                return next;
                              });
                              if (committed !== graceVal) {
                                updateRow(idx, { grace_minutes: committed });
                              }
                            }}
                            onKeyDown={(e) => {
                              if (!isImeComposing(e) && e.key === "Enter") {
                                (e.currentTarget as HTMLInputElement).blur();
                              }
                            }}
                          />
                        </label>
                        <label className="appointment-24h-toggle">
                          <input
                            type="checkbox"
                            aria-label={`Appointment ${idx + 1} 24h linger`}
                            checked={is24hLinger}
                            disabled={rowFieldsLocked}
                            onChange={(e) =>
                              updateRow(idx, {
                                linger_minutes: e.target.checked
                                  ? MAX_APPOINTMENT_LINGER_MINUTES
                                  : DEFAULT_APPOINTMENT_LINGER_MINUTES,
                              })
                            }
                          />
                          <span>24h linger</span>
                        </label>
                      </div>
                    )}

                    <AppointmentAttendeesPicker
                      attendees={appt.meeting_with ?? []}
                      unitKind={unitKind}
                      unitId={unitId}
                      participants={participants}
                      parties={parties}
                      personaName={personaName}
                      disabled={rowFieldsLocked}
                      hiddenInPlayerMode={Boolean(appt.meeting_with_hidden)}
                      ariaLabel={`Appointment ${idx + 1}`}
                      onChange={(nextMw) => updateRow(idx, { meeting_with: nextMw })}
                    />

                    {appt.group_id && (
                      <div className="appointment-group-hint">
                        <span>Linked meeting — deleting affects all mirrored schedules.</span>
                      </div>
                    )}

                    <div className="appointment-row-bottom">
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
                                disabled={rowFieldsLocked}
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
                        type="text"
                        aria-label={`Appointment ${idx + 1} activity`}
                        className="field-input appointment-label-input"
                        placeholder="Activity / purpose (optional)"
                        maxLength={120}
                        value={appt.label ?? ""}
                        disabled={isLocked}
                        onChange={(e) => updateRow(idx, { label: e.target.value || null })}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {showMirrorToggle && (
            <label className="appointment-mirror-toggle">
              <input
                type="checkbox"
                checked={mirrorToAttendees}
                disabled={isLocked}
                onChange={(e) => onToggleMirrorToAttendees?.(e.target.checked)}
              />
              <span>Mirror onto attendees&apos; schedules</span>
            </label>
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
