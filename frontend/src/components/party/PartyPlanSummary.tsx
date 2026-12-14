import React from "react";
import { CalendarCheck, Clock, Route } from "lucide-react";
import type { LocationEdge, PartyRecord } from "../../types";
import {
  hasLiveOngoingAppointment,
  isAppointmentOngoing,
} from "../../utils/appointmentAttendeeHelpers";
import {
  evaluateClockPlanDisplay,
  formatAppointmentStatusLabel,
  sortAppointments,
} from "../../utils/appointmentHelpers";
import { isSecretRoutineLocationId } from "../../utils/movementHelpers";
import {
  formatRoutineCompactDayBadge,
  getRouteStopsFromPlan,
} from "../../utils/scheduleHelpers";

export interface PartyPlanSummaryProps {
  plan: NonNullable<PartyRecord["movement_plan"]>;
  currentLocationId: string;
  compact?: boolean;
  worldTimestamp: string | null;
  edges: LocationEdge[];
  locNameById: Record<string, string>;
  playerReachableIds: Set<string> | undefined;
}

export const PartyPlanSummary: React.FC<PartyPlanSummaryProps> = ({
  plan,
  currentLocationId,
  compact = false,
  worldTimestamp,
  edges,
  locNameById,
  playerReachableIds,
}) => {
  const routeStops = getRouteStopsFromPlan(plan);
  const hasRoute = routeStops.length > 0;
  const routineEntries = plan.routine_entries ?? [];
  const appointments = sortAppointments(plan.appointments ?? []);
  const hasAppts = appointments.length > 0;
  const routePausedForAppt = Boolean(hasRoute && plan.route_suspended_by_appointment_id);
  const showApptsNow = (!hasRoute || hasLiveOngoingAppointment(plan)) && hasAppts;
  const isClockMode = !hasRoute && (hasAppts || routineEntries.length > 0);
  const clockDisplay = evaluateClockPlanDisplay({
    plan,
    currentLocationId,
    worldTimestamp,
    edges,
    locNameById,
    allowedLocationIds: playerReachableIds,
  });

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 4,
        marginTop: 4,
        ...(compact ? { marginLeft: 0 } : {}),
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        <span className="movement-status-badge">
          {!hasRoute && hasAppts ? <CalendarCheck size={10} /> : isClockMode ? <Clock size={10} /> : <Route size={10} />}
          <span>{clockDisplay.statusLabel}</span>
        </span>
        {hasRoute && hasAppts && !routePausedForAppt && (
          <span className="schedule-mini-chip" title="Resumes appointments once this Route finishes">
            then Appts ({appointments.length})
          </span>
        )}
        {routePausedForAppt && (
          <span className="schedule-mini-chip" title="Route paused until the active meeting finishes">
            Route paused for meeting
          </span>
        )}
        {hasRoute && routineEntries.length > 0 && (
          <span className="schedule-mini-chip" title="Resumes Routine once this Route finishes">
            then Routine ({routineEntries.length})
          </span>
        )}
        {clockDisplay.herePill && (
          <span
            className={`schedule-pill ${
              clockDisplay.herePill.tone === "overdue"
                ? "schedule-pill--overdue"
                : "schedule-pill--upcoming"
            }`}
            title={clockDisplay.herePill.title}
          >
            {clockDisplay.herePill.label}
          </span>
        )}
      </div>
      {showApptsNow && (
        <div className="routine-stop-chips">
          {appointments.map((appt, idx) => {
            const hiddenStop =
              isSecretRoutineLocationId(appt.location_id) ||
              (playerReachableIds !== undefined && !playerReachableIds.has(appt.location_id));
            const st = isAppointmentOngoing(appt) || appt.end_requested_at
              ? ` · ${formatAppointmentStatusLabel(appt, worldTimestamp, plan.active_appointment_id).label}`
              : "";
            return (
              <span
                key={appt.id || `appt-${idx}`}
                className={`routine-stop-chip${
                  plan.active_appointment_id === appt.id || isAppointmentOngoing(appt)
                    ? " routine-stop-chip--active"
                    : ""
                }`}
              >
                {appt.scheduled_arrival_at}{" "}
                {hiddenStop ? "Secret" : locNameById[appt.location_id] || appt.location_id}
                {!hiddenStop && appt.label ? ` · ${appt.label}` : ""}
                {st}
              </span>
            );
          })}
        </div>
      )}
      {!hasRoute && routineEntries.length > 0 && (
        <div className="routine-stop-chips">
          {routineEntries.map((entry, idx) => {
            const hiddenStop =
              isSecretRoutineLocationId(entry.location_id) ||
              (playerReachableIds !== undefined && !playerReachableIds.has(entry.location_id));
            const dayBadge = !hiddenStop
              ? formatRoutineCompactDayBadge(entry.days_of_week)
              : null;
            return (
              <span
                key={`${entry.target_time}-${entry.location_id}-${idx}`}
                className={`routine-stop-chip${idx === plan.target_index ? " routine-stop-chip--active" : ""}`}
              >
                {entry.target_time}{" "}
                {hiddenStop ? "Secret" : locNameById[entry.location_id] || entry.location_id}
                {!hiddenStop && entry.label ? ` · ${entry.label}` : ""}
                {dayBadge && <span className="routine-chip-day-tag">{dayBadge}</span>}
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
};
