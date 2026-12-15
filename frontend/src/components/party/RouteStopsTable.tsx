import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Loader2, MapPin, Plus, Repeat, Route, Sparkles, Trash2 } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  MovementPlan,
  RouteStop,
} from "../../types";
import { isSecretRoutineLocationId } from "../../utils/movementHelpers";
import {
  LINGER_PRESETS,
  computeRouteLegEstimate,
  formatLingerMinutes,
  formatTravelMinutesCompact,
} from "../../utils/scheduleHelpers";
import type { EligibleRouteSource } from "../../utils/scheduleImportHelpers";
import { ScheduleImportPopover } from "./ScheduleImportPopover";

export interface RouteStopsTableProps {
  unitLabel: string;
  stops: RouteStop[];
  existingPlan?: MovementPlan | null;
  currentLocationId: string;
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds?: string[];
  unlockLore: boolean;
  knownSecretLinks: MovementLinkOverride[];
  bypassBlockedLinks: MovementLinkOverride[];
  unitSpeedModifier: number;
  loop: boolean;
  showDepartNextTurn?: boolean;
  departNextTurn?: boolean;
  isLocked: boolean;
  suggesting?: boolean;
  hasRoutineFallback: boolean;
  importSources?: readonly EligibleRouteSource[];
  onImportRoute?: (source: EligibleRouteSource) => void;
  onChangeStops: (next: RouteStop[]) => void;
  onToggleLoop: (next: boolean) => void;
  onToggleDepartNextTurn?: (next: boolean) => void;
  onClearRoute: () => void;
  onPickMultiStops: () => void;
  onPickSingleStop: (index: number) => void;
  onSuggestRoute?: () => void;
}

export const RouteStopsTable: React.FC<RouteStopsTableProps> = ({
  unitLabel,
  stops,
  existingPlan,
  currentLocationId,
  locations,
  edges,
  revealedEdgeIds,
  unlockLore,
  knownSecretLinks,
  bypassBlockedLinks,
  unitSpeedModifier,
  loop,
  showDepartNextTurn = false,
  departNextTurn = false,
  isLocked,
  suggesting = false,
  hasRoutineFallback,
  importSources = [],
  onImportRoute,
  onChangeStops,
  onToggleLoop,
  onToggleDepartNextTurn,
  onClearRoute,
  onPickMultiStops,
  onPickSingleStop,
  onSuggestRoute,
}) => {
  const [importOpen, setImportOpen] = useState(false);
  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const distinctLocationsCount = useMemo(
    () => new Set(stops.map((s) => s.location_id).filter((id) => id && !isSecretRoutineLocationId(id))).size,
    [stops]
  );

  const legEstimates = useMemo(() => {
    return stops.map((stop, idx) => {
      const fromId = idx === 0 ? currentLocationId : stops[idx - 1].location_id;
      if (isSecretRoutineLocationId(stop.location_id) || isSecretRoutineLocationId(fromId)) {
        return { hidden: true, reachable: false, travelMinutes: 0, hops: 0 };
      }
      const est = computeRouteLegEstimate({
        fromId,
        toId: stop.location_id,
        edges,
        unlockLore,
        revealedEdgeIds,
        knownSecretLinks,
        bypassBlockedLinks,
        unitSpeedModifier,
      });
      return { hidden: false, ...est };
    });
  }, [stops, currentLocationId, edges, unlockLore, revealedEdgeIds, knownSecretLinks, bypassBlockedLinks, unitSpeedModifier]);

  const getStopStatus = (idx: number): { label: string; tone: string } => {
    if (!existingPlan || ((existingPlan.route_stops?.length ?? 0) === 0 && existingPlan.target_location_ids.length === 0)) {
      return { label: idx === 0 ? "Next" : "Queued", tone: idx === 0 ? "active" : "queued" };
    }
    const targetIdx = existingPlan.target_index ?? 0;
    if (idx === targetIdx) {
      if (existingPlan.status === "blocked") return { label: "Blocked", tone: "blocked" };
      if (existingPlan.status === "waiting_at_threshold") {
        return { label: "Waiting at threshold", tone: "dwelling" };
      }
      if (
        existingPlan.status === "paused_on_scene" ||
        existingPlan.status === "paused_in_player_party" ||
        existingPlan.status === "paused_in_npc_party"
      ) {
        return { label: "Paused", tone: "paused" };
      }
      if (existingPlan.status === "dwelling") return { label: "Lingering", tone: "dwelling" };
      if (existingPlan.in_transit || existingPlan.status === "moving") return { label: "In transit", tone: "active" };
      if (existingPlan.status === "arrived") return { label: "Done", tone: "done" };
      return { label: "Queued", tone: "queued" };
    }
    if (!existingPlan.loop && idx < targetIdx) {
      return { label: "Done", tone: "done" };
    }
    return { label: "Queued", tone: "queued" };
  };

  const moveStop = (idx: number, delta: -1 | 1) => {
    const swapIdx = idx + delta;
    if (swapIdx < 0 || swapIdx >= stops.length) return;
    const next = [...stops];
    [next[idx], next[swapIdx]] = [next[swapIdx], next[idx]];
    onChangeStops(next);
  };

  const buildLingerOptions = (currentMins: number): number[] => {
    const set = new Set(LINGER_PRESETS.map((p) => p.minutes));
    set.add(Math.max(0, Math.min(10080, Math.round(currentMins))));
    return Array.from(set).sort((a, b) => a - b);
  };

  const canShowImport =
    stops.length === 0 && importSources.length > 0 && Boolean(onImportRoute);

  return (
    <section
      className={`schedule-section${importOpen ? " has-active-popover" : ""}`}
      aria-label={`Active Route for ${unitLabel}`}
    >
      <div className="schedule-section-header">
        <div className="schedule-section-title-group">
          <Route size={14} />
          <h4>Route</h4>
          <span className="schedule-section-subtitle">
            {stops.length > 0
              ? loop
                ? "Looping patrol (overrides Routine until cleared)"
                : hasRoutineFallback
                ? "Overrides Routine until finished, then resumes Routine"
                : "Ordered one-off journey"
              : "No active Route — unit follows Routine or stays put"}
          </span>
        </div>
        <div className="schedule-section-actions">
          {stops.length === 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={isLocked || locations.length === 0}
              onClick={onPickMultiStops}
              title="Pick route stops on the map"
            >
              <Plus size={12} />
              <span>New</span>
            </button>
          )}
          {canShowImport && (
            <ScheduleImportPopover
              category="route"
              disabled={isLocked}
              routeSources={importSources}
              onOpenChange={setImportOpen}
              onSelectRoute={onImportRoute}
            />
          )}
          {onSuggestRoute && (
            <button
              type="button"
              className="btn btn-ai-assist btn-sm"
              disabled={isLocked || suggesting || locations.length === 0}
              onClick={onSuggestRoute}
              title="Draft an ordered Route with AI"
            >
              {suggesting ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} />}
              <span>Suggest</span>
            </button>
          )}
          {stops.length > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm btn-danger-subtle"
              disabled={isLocked}
              onClick={onClearRoute}
              title="Clear active Route"
            >
              <Trash2 size={11} />
              <span>Clear Route</span>
            </button>
          )}
        </div>
      </div>

      {stops.some((s) => isSecretRoutineLocationId(s.location_id)) && (
        <div className="routine-notice-info" role="note">
          One or more route destinations are hidden in Player Mode; saving replaces the route with visible stops only.
        </div>
      )}

      {stops.length === 0 ? (
        <div className="schedule-empty-route">
          <p className="muted" style={{ margin: 0, fontSize: "0.76rem" }}>
            Queue one or more destinations on the map to temporarily override {unitLabel}&apos;s routine.
          </p>
        </div>
      ) : (
        <div className="route-stops-table-wrap">
          <table className="route-stops-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Destination</th>
                <th>Activity</th>
                <th>Travel</th>
                <th>Linger</th>
                <th>Status</th>
                <th aria-label="Row actions" />
              </tr>
            </thead>
            <tbody>
              {stops.map((stop, idx) => {
                const isSecret = isSecretRoutineLocationId(stop.location_id);
                const locLabel = isSecret
                  ? "Hidden / Unrevealed"
                  : locNameById[stop.location_id] || stop.location_id;
                const est = legEstimates[idx];
                const st = getStopStatus(idx);
                const lingerChoices = buildLingerOptions(stop.linger_minutes);

                return (
                  <tr key={`${stop.location_id}-${idx}`}>
                    <td className="route-stop-num">{idx + 1}</td>
                    <td>
                      <button
                        type="button"
                        className="schedule-dest-btn"
                        disabled={isLocked || isSecret}
                        onClick={() => onPickSingleStop(idx)}
                        title={isSecret ? "Requires GM Mode to inspect" : "Pick destination on map"}
                      >
                        <MapPin size={11} />
                        <span>{locLabel}</span>
                      </button>
                    </td>
                    <td>
                      <input
                        type="text"
                        maxLength={120}
                        className="field-input route-activity-input"
                        placeholder={isSecret ? "Hidden" : "Task / activity..."}
                        value={stop.label ?? ""}
                        disabled={isLocked || isSecret}
                        onChange={(e) => {
                          const val = e.target.value;
                          onChangeStops(
                            stops.map((s, i) => (i === idx ? { ...s, label: val || null } : s))
                          );
                        }}
                      />
                    </td>
                    <td className="route-travel-cell">
                      {est.hidden ? (
                        <span className="muted">Hidden</span>
                      ) : stop.location_id === (idx === 0 ? currentLocationId : stops[idx - 1].location_id) ? (
                        <span className="muted">Here</span>
                      ) : est.reachable ? (
                        <span>
                          {formatTravelMinutesCompact(est.travelMinutes)} · {est.hops}h
                        </span>
                      ) : (
                        <span className="route-travel-blocked">Blocked</span>
                      )}
                    </td>
                    <td>
                      <select
                        aria-label={`Stop ${idx + 1} linger duration`}
                        className="field-select route-linger-select"
                        value={String(stop.linger_minutes)}
                        disabled={isLocked}
                        onChange={(e) => {
                          const mins = Number(e.target.value) || 0;
                          onChangeStops(
                            stops.map((s, i) => (i === idx ? { ...s, linger_minutes: mins } : s))
                          );
                        }}
                      >
                        {lingerChoices.map((m) => (
                          <option key={m} value={String(m)}>
                            {formatLingerMinutes(m)}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <span className={`route-status-pill route-status-pill--${st.tone}`}>
                        {st.label}
                      </span>
                    </td>
                    <td>
                      <div className="route-row-actions">
                        <button
                          type="button"
                          className="icon-btn-sm"
                          disabled={isLocked || idx === 0}
                          onClick={() => moveStop(idx, -1)}
                          aria-label={`Move stop ${idx + 1} up`}
                        >
                          <ArrowUp size={11} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn-sm"
                          disabled={isLocked || idx === stops.length - 1}
                          onClick={() => moveStop(idx, 1)}
                          aria-label={`Move stop ${idx + 1} down`}
                        >
                          <ArrowDown size={11} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn-sm schedule-row-delete-btn"
                          disabled={isLocked}
                          onClick={() => onChangeStops(stops.filter((_, i) => i !== idx))}
                          aria-label={`Remove stop ${idx + 1}`}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          <div className="route-table-footer">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={isLocked || locations.length === 0}
              onClick={onPickMultiStops}
            >
              <Plus size={12} />
              <span>Edit / Pick Stops on Map</span>
            </button>
            <label className="route-loop-toggle">
              <input
                type="checkbox"
                checked={loop}
                disabled={isLocked || distinctLocationsCount < 2}
                onChange={(e) => onToggleLoop(e.target.checked)}
              />
              <Repeat size={11} />
              <span>Loop Patrol</span>
            </label>
            {showDepartNextTurn && onToggleDepartNextTurn && (
              <label
                className="route-loop-toggle"
                title="When checked, this unit leaves the current location on the very next turn along Stop 1"
              >
                <input
                  type="checkbox"
                  checked={departNextTurn}
                  disabled={isLocked}
                  onChange={(e) => onToggleDepartNextTurn(e.target.checked)}
                />
                <span>Depart next turn</span>
              </label>
            )}
          </div>
        </div>
      )}
    </section>
  );
};
