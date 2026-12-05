import React from "react";
import { Clock, Route } from "lucide-react";
import type { LocationEdge, PartyRecord } from "../../types";
import {
  evaluateRoutinePlanDisplay,
  formatTransitStatusLabel,
  isSecretRoutineLocationId,
} from "../../utils/movementHelpers";
import { getRouteStopsFromPlan } from "../../utils/scheduleHelpers";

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
  const isRoutineActive = !hasRoute && routineEntries.length > 0;
  const display = isRoutineActive
    ? evaluateRoutinePlanDisplay({
        plan,
        currentLocationId,
        worldTimestamp,
        edges,
        locNameById,
        allowedLocationIds: playerReachableIds,
      })
    : null;
  const statusText = display
    ? display.elsewhereLabel
    : formatTransitStatusLabel(
        plan,
        locNameById,
        playerReachableIds,
        worldTimestamp,
        currentLocationId,
        edges
      );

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
          {isRoutineActive ? <Clock size={10} /> : <Route size={10} />}
          <span>{statusText}</span>
        </span>
        {hasRoute && routineEntries.length > 0 && (
          <span className="schedule-mini-chip" title="Resumes Routine once this Route finishes">
            then Routine ({routineEntries.length})
          </span>
        )}
        {display?.herePill && (
          <span
            className={`schedule-pill ${
              display.herePill.tone === "overdue"
                ? "schedule-pill--overdue"
                : "schedule-pill--upcoming"
            }`}
            title={display.herePill.title}
          >
            {display.herePill.label}
          </span>
        )}
      </div>
      {isRoutineActive && (
        <div className="routine-stop-chips">
          {routineEntries.map((entry, idx) => {
            const hiddenStop =
              isSecretRoutineLocationId(entry.location_id) ||
              (playerReachableIds !== undefined && !playerReachableIds.has(entry.location_id));
            return (
              <span
                key={`${entry.target_time}-${entry.location_id}-${idx}`}
                className={`routine-stop-chip${idx === plan.target_index ? " routine-stop-chip--active" : ""}`}
              >
                {entry.target_time}{" "}
                {hiddenStop ? "Secret" : locNameById[entry.location_id] || entry.location_id}
                {!hiddenStop && entry.label ? ` · ${entry.label}` : ""}
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
};
