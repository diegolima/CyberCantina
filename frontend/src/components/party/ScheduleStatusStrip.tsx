import React from "react";
import { ArrowUpRight, Clock, MapPin, Repeat, Route } from "lucide-react";
import type { LocationEdge, LocationNode, MovementPlan } from "../../types";
import { evaluateClockPlanDisplay } from "../../utils/appointmentHelpers";
import {
  formatWorldClockWithWeekday,
  getRouteStopsFromPlan,
} from "../../utils/scheduleHelpers";

export interface ScheduleStatusStripProps {
  currentLocationId: string;
  currentLocation?: LocationNode | null;
  worldTimestamp?: string | null;
  existingPlan?: MovementPlan | null;
  edges: LocationEdge[];
  locNameById: Record<string, string>;
  allowedLocationIds?: Set<string>;
  onClickLocation?: () => void;
}

export const ScheduleStatusStrip: React.FC<ScheduleStatusStripProps> = ({
  currentLocationId,
  currentLocation,
  worldTimestamp,
  existingPlan,
  edges,
  locNameById,
  allowedLocationIds,
  onClickLocation,
}) => {
  const isHiddenCurrent = Boolean(
    allowedLocationIds && currentLocationId && !allowedLocationIds.has(currentLocationId)
  );
  const locName = isHiddenCurrent
    ? "Hidden / Unrevealed"
    : currentLocation?.name || locNameById[currentLocationId] || currentLocationId || "Unknown";
  const clockLabel = formatWorldClockWithWeekday(worldTimestamp);
  const routeStops = getRouteStopsFromPlan(existingPlan);
  const statusText = existingPlan
    ? evaluateClockPlanDisplay({
        plan: existingPlan,
        currentLocationId,
        worldTimestamp: worldTimestamp ?? null,
        edges,
        locNameById,
        allowedLocationIds,
      }).statusLabel
    : "No active schedule";

  return (
    <div className="schedule-status-strip">
      <div className="schedule-status-left">
        <span className="schedule-status-label">Current Location:</span>
        {onClickLocation && !isHiddenCurrent ? (
          <button
            type="button"
            className="schedule-loc-pill schedule-loc-pill--interactive"
            onClick={onClickLocation}
            title="Inspect or focus location on map"
          >
            <MapPin size={12} />
            <span>{locName}</span>
            <ArrowUpRight size={11} aria-hidden="true" />
          </button>
        ) : (
          <span className="schedule-loc-pill">
            <MapPin size={12} />
            <span>{locName}</span>
          </span>
        )}
      </div>

      <div className="schedule-status-right">
        <span className="schedule-clock-chip" title="Current world clock">
          <Clock size={11} />
          <span>{clockLabel}</span>
        </span>
        <span className="movement-status-badge" title="Current live movement state">
          {routeStops.length > 0 ? <Route size={11} /> : <Clock size={11} />}
          <span>{statusText}</span>
        </span>
        {existingPlan && routeStops.length > 0 && existingPlan.loop && !existingPlan.route_suspended_by_appointment_id && (
          <span className="schedule-mini-chip">
            <Repeat size={10} /> Looping
          </span>
        )}
        {existingPlan?.route_suspended_by_appointment_id && (
          <span className="schedule-mini-chip" title="Route paused until the active meeting finishes">
            Route paused for meeting
          </span>
        )}
      </div>
    </div>
  );
};
