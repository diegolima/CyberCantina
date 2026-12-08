import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Clock,
  Loader2,
  Plus,
  Route,
  Users,
  X,
  XCircle,
} from "lucide-react";
import type {
  AppointmentEntry,
  CharacterStateSnapshot,
  GmMovementPlanAction,
  GmMovementPlanProposalDraft,
  GmMovementProposal,
  LocationEdge,
  LocationNode,
  MovementPlanMode,
  PartyRecord,
  RouteStop,
  RoutineEntry,
} from "../../types";
import {
  getAppointmentValidationError,
  sortAppointments,
} from "../../utils/appointmentHelpers";
import {
  computeNonSecretReachableLocationIds,
  hasInvalidRoutineTimes,
  isSecretRoutineLocationId,
  isWorldClockParseable,
  normalizeRoutineHhmm,
} from "../../utils/movementHelpers";
import {
  LINGER_PRESETS,
  findRoutineScheduleOverlaps,
  formatLingerMinutes,
  isGmProposalRouteDepartureEligible,
  sortRoutineEntriesWithDays,
} from "../../utils/scheduleHelpers";
import { AppointmentsSection } from "../party/AppointmentsSection";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";

const EMPTY_LOCATIONS: LocationNode[] = [];
const EMPTY_EDGES: LocationEdge[] = [];
const EMPTY_IDS: string[] = [];
const EMPTY_PARTIES: PartyRecord[] = [];
const EMPTY_STATES: Record<string, CharacterStateSnapshot> = {};

export interface GmMovementProposalCardProps {
  proposal: GmMovementProposal;
  unlockLore: boolean;
  visibleLocations?: LocationNode[];
  visibleEdges?: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  activeLocationId?: string | null;
  worldTimestamp?: string | null;
  parties?: PartyRecord[];
  characterStates?: Record<string, CharacterStateSnapshot>;
  isBusy?: boolean;
  error?: string | null;
  onConfirm?: (draft: GmMovementPlanProposalDraft) => void;
  onCancel?: () => void;
  onOpenPartyModal?: () => void;
}

export const GmMovementProposalCard: React.FC<GmMovementProposalCardProps> = ({
  proposal,
  unlockLore,
  visibleLocations = EMPTY_LOCATIONS,
  visibleEdges = EMPTY_EDGES,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  activeLocationId = null,
  worldTimestamp,
  parties = EMPTY_PARTIES,
  characterStates = EMPTY_STATES,
  isBusy = false,
  error = null,
  onConfirm,
  onCancel,
  onOpenPartyModal,
}) => {
  const hydrateRouteStops = (draft: GmMovementPlanProposalDraft): RouteStop[] =>
    draft.route_stops && draft.route_stops.length > 0
      ? draft.route_stops.map((s) => ({ ...s }))
      : (draft.target_location_ids ?? []).map((id) => ({
          location_id: id,
          label: null,
          linger_minutes: draft.dwell_minutes ?? 0,
        }));

  const [action, setAction] = useState<GmMovementPlanAction>(proposal.draft.action);
  const [mode, setMode] = useState<MovementPlanMode>(proposal.draft.mode);
  const [routeStops, setRouteStops] = useState<RouteStop[]>(() =>
    hydrateRouteStops(proposal.draft)
  );
  const [routineEntries, setRoutineEntries] = useState<RoutineEntry[]>(
    proposal.draft.routine_entries ?? []
  );
  const [appointments, setAppointments] = useState<AppointmentEntry[]>(
    () => sortAppointments(proposal.draft.appointments ?? [])
  );
  const [loop, setLoop] = useState<boolean>(Boolean(proposal.draft.loop));
  const [departNextTurn, setDepartNextTurn] = useState<boolean>(
    Boolean(proposal.draft.depart_next_turn)
  );
  const [dwellMinutes, setDwellMinutes] = useState<string>(
    String(proposal.draft.dwell_minutes ?? 0)
  );
  const [speedInput, setSpeedInput] = useState<string>(
    String(proposal.draft.unit_speed_modifier ?? 1.0)
  );
  const [pendingWaypointId, setPendingWaypointId] = useState<string>("");
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    setAction(proposal.draft.action);
    setMode(proposal.draft.mode);
    setRouteStops(hydrateRouteStops(proposal.draft));
    setRoutineEntries(proposal.draft.routine_entries ?? []);
    setAppointments(sortAppointments(proposal.draft.appointments ?? []));
    setLoop(Boolean(proposal.draft.loop));
    setDepartNextTurn(Boolean(proposal.draft.depart_next_turn));
    setDwellMinutes(String(proposal.draft.dwell_minutes ?? 0));
    setSpeedInput(String(proposal.draft.unit_speed_modifier ?? 1.0));
    setLocalError(null);
  }, [proposal.id, proposal.draft]);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of visibleLocations) {
      map[loc.id] = loc.name;
    }
    return map;
  }, [visibleLocations]);

  const worldStartId = useMemo(
    () =>
      visibleLocations.find((l) => l.is_starting_location)?.id ??
      visibleLocations[0]?.id ??
      activeLocationId ??
      undefined,
    [visibleLocations, activeLocationId]
  );

  const allowedLocations = useMemo(() => {
    if (visibleLocations.length === 0) return EMPTY_LOCATIONS;
    if (unlockLore) {
      return visibleLocations.filter((l) => !isSecretRoutineLocationId(l.id));
    }
    const reachableIds = computeNonSecretReachableLocationIds(
      visibleLocations,
      visibleEdges,
      {
        startLocationId: worldStartId,
        revealedEdgeIds,
        visitedLocationIds,
        currentLocationId: activeLocationId ?? undefined,
      }
    );
    return visibleLocations.filter((l) => reachableIds.has(l.id));
  }, [
    visibleLocations,
    visibleEdges,
    unlockLore,
    worldStartId,
    activeLocationId,
    revealedEdgeIds,
    visitedLocationIds,
  ]);

  const unitStartLocationId = useMemo(() => {
    if (proposal.draft.unit_kind === "party") {
      const matchedParty = parties.find((p) => p.id === proposal.draft.unit_id);
      if (matchedParty?.location_id) return matchedParty.location_id;
    } else {
      const st = characterStates[proposal.draft.unit_id];
      if (st?.current_location_id) return st.current_location_id;
    }
    return activeLocationId ?? undefined;
  }, [
    proposal.draft.unit_kind,
    proposal.draft.unit_id,
    parties,
    characterStates,
    activeLocationId,
  ]);

  const clockParseable =
    worldTimestamp === undefined ? true : isWorldClockParseable(worldTimestamp);

  const allowedLocationIds = useMemo(
    () => new Set(allowedLocations.map((l) => l.id)),
    [allowedLocations]
  );

  const effectivePendingWaypointId = useMemo(() => {
    if (pendingWaypointId && allowedLocationIds.has(pendingWaypointId)) {
      return pendingWaypointId;
    }
    const lastId = routeStops[routeStops.length - 1]?.location_id;
    return (
      allowedLocations.find((l) => l.id !== lastId)?.id ??
      allowedLocations[0]?.id ??
      ""
    );
  }, [pendingWaypointId, allowedLocationIds, allowedLocations, routeStops]);

  const parsedSpeedNum = Number(speedInput);
  const clampedSpeed = Number.isFinite(parsedSpeedNum) && parsedSpeedNum > 0
    ? Math.max(0.25, Math.min(10, Math.round(parsedSpeedNum * 100) / 100))
    : 1.0;

  const routeDepartureEligible = isGmProposalRouteDepartureEligible({
    action,
    unitKind: proposal.draft.unit_kind,
    unitId: proposal.draft.unit_id,
    parties,
    characterStates,
    currentLocationId: unitStartLocationId,
    playerLocationId: activeLocationId,
    routeStops,
    edges: visibleEdges,
    unlockLore,
    revealedEdgeIds,
    unitSpeedModifier: clampedSpeed,
  });

  useEffect(() => {
    if (!routeDepartureEligible && departNextTurn) {
      setDepartNextTurn(false);
    }
  }, [routeDepartureEligible, departNextTurn]);

  if (proposal.status === "confirmed") {
    return (
      <div className="gm-codex-proposal-card gm-codex-proposal-card--confirmed gm-movement-proposal-card">
        <div className="gm-codex-proposal-status-row">
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
          <span className="gm-codex-proposal-status-text">
            {proposal.draft.action === "clear"
              ? "Cleared movement plan"
              : proposal.draft.action === "clear_appointments"
                ? "Cleared appointments"
                : proposal.draft.mode === "routine"
                  ? (proposal.draft.appointments?.length ?? 0) > 0 &&
                    proposal.draft.routine_entries.length === 0
                    ? "Applied dated appointments"
                    : "Applied daily schedule"
                  : "Applied waypoint route"}{" "}
            · <strong>{proposal.draft.unit_name}</strong>
          </span>
          {onOpenPartyModal && (
            <button
              type="button"
              className="btn gm-codex-open-btn"
              onClick={onOpenPartyModal}
            >
              <Users size={12} />
              <span>Open Party Modal</span>
            </button>
          )}
        </div>
      </div>
    );
  }

  if (proposal.status === "cancelled") {
    return (
      <div className="gm-codex-proposal-card gm-codex-proposal-card--cancelled gm-movement-proposal-card">
        <div className="gm-codex-proposal-status-row">
          <XCircle size={13} />
          <span className="gm-codex-proposal-status-text">
            Movement plan proposal dismissed ({proposal.draft.unit_name})
          </span>
        </div>
      </div>
    );
  }

  const isClearAction =
    action === "clear" ||
    action === "clear_route" ||
    action === "clear_routine" ||
    action === "clear_appointments";
  const hasSecretStopsInDraft =
    !isClearAction &&
    (routineEntries.some(
      (e) =>
        isSecretRoutineLocationId(e.location_id) ||
        (!unlockLore &&
          visibleLocations.length > 0 &&
          !allowedLocationIds.has(e.location_id))
    ) ||
      appointments.some(
        (a) =>
          isSecretRoutineLocationId(a.location_id) ||
          (!unlockLore &&
            visibleLocations.length > 0 &&
            !allowedLocationIds.has(a.location_id))
      ) ||
      routeStops.some(
        (s) =>
          isSecretRoutineLocationId(s.location_id) ||
          (!unlockLore &&
            visibleLocations.length > 0 &&
            !allowedLocationIds.has(s.location_id))
      ));
  const isHiddenRedacted = Boolean(
    !unlockLore && (proposal.has_hidden_secret_stops || hasSecretStopsInDraft)
  );

  const parsedDwellNum = Number(dwellMinutes);
  const clampedDwell = Number.isFinite(parsedDwellNum) && parsedDwellNum >= 0
    ? Math.max(0, Math.min(10080, Math.round(parsedDwellNum)))
    : 0;

  const apptError = !isClearAction
    ? getAppointmentValidationError(appointments, worldTimestamp ?? null, worldTimestamp === undefined)
    : null;
  let validationProblem: string | null = null;
  if (!isClearAction) {
    if (hasSecretStopsInDraft) {
      validationProblem =
        "Draft references hidden/unrevealed locations. Replace or remove redacted stops (or enable GM Mode) before applying.";
    } else if (apptError) {
      validationProblem = apptError;
    } else if (routineEntries.length === 0 && appointments.length === 0 && routeStops.length === 0) {
      validationProblem =
        mode === "routine"
          ? "At least 1 appointment or daily routine stop is required."
          : "At least 1 route stop is required.";
    } else if (routineEntries.length > 0) {
      if (hasInvalidRoutineTimes(routineEntries)) {
        validationProblem = "All routine stop times must be valid 24-hour HH:MM values.";
      } else if (findRoutineScheduleOverlaps(routineEntries).size > 0) {
        validationProblem = "Overlapping routine time and weekday stops are not allowed.";
      }
    }
  }

  const displayError = error || localError;

  const handleMoveWaypoint = (idx: number, delta: -1 | 1) => {
    const nextIdx = idx + delta;
    if (nextIdx < 0 || nextIdx >= routeStops.length) return;
    const copy = [...routeStops];
    const tmp = copy[idx];
    copy[idx] = copy[nextIdx];
    copy[nextIdx] = tmp;
    setRouteStops(copy);
    if (localError) setLocalError(null);
  };

  const handleConfirmClick = () => {
    if (isBusy) return;
    if (validationProblem) {
      setLocalError(validationProblem);
      return;
    }
    setLocalError(null);
    const cleanedRoutine =
      action !== "clear" && action !== "clear_routine" && routineEntries.length > 0
        ? sortRoutineEntriesWithDays(
            routineEntries.map((entry) => ({
              target_time: normalizeRoutineHhmm(entry.target_time) ?? entry.target_time.trim(),
              location_id: entry.location_id,
              label: entry.label?.trim() ? entry.label.trim() : null,
              days_of_week: entry.days_of_week ?? null,
            }))
          )
        : [];
    const cleanedAppointments =
      action !== "clear" && action !== "clear_appointments" && appointments.length > 0
        ? sortAppointments(
            appointments.map((a) => ({
              ...a,
              label: a.label?.trim() ? a.label.trim() : null,
            }))
          )
        : [];
    const cleanedStops =
      action !== "clear" && action !== "clear_route" ? routeStops.map((s) => ({ ...s })) : [];
    const cleanedWaypoints = cleanedStops.map((s) => s.location_id);
    onConfirm?.({
      ...proposal.draft,
      action,
      mode: !isClearAction ? (cleanedStops.length > 0 ? "manual" : "routine") : proposal.draft.mode,
      target_location_ids: cleanedWaypoints,
      route_stops: cleanedStops,
      routine_entries: cleanedRoutine,
      appointments: cleanedAppointments,
      loop: cleanedStops.length > 0 ? loop : false,
      dwell_minutes: cleanedStops[0]?.linger_minutes ?? clampedDwell,
      depart_next_turn:
        action === "set" && cleanedStops.length > 0 && routeDepartureEligible
          ? departNextTurn
          : false,
      unit_speed_modifier: clampedSpeed,
    });
  };

  return (
    <div
      className="gm-codex-proposal-card gm-movement-proposal-card"
      role="region"
      aria-label="Proposed Movement Plan"
    >
      <div className="gm-codex-proposal-head">
        <div className="gm-codex-proposal-title-row">
          {isClearAction ? (
            <XCircle size={14} color="var(--accent-rose)" />
          ) : mode === "routine" ? (
            <Clock size={14} color="var(--accent-amber)" />
          ) : (
            <Route size={14} color="var(--accent-amber)" />
          )}
          <strong>
            {action === "clear"
              ? "Proposed Schedule Removal"
              : action === "clear_route"
              ? "Proposed Route Removal"
              : action === "clear_routine"
              ? "Proposed Routine Removal"
              : action === "clear_appointments"
              ? "Proposed Appointments Removal"
              : mode === "routine"
              ? appointments.length > 0 && routineEntries.length === 0
                ? "Proposed Appointments"
                : appointments.length > 0
                ? "Proposed Daily Routine & Appointments"
                : "Proposed Daily Routine"
              : "Proposed Waypoint Route"}
          </strong>
        </div>
        <span className="gm-movement-unit-pill">
          {proposal.draft.unit_kind === "party" ? "Party" : "NPC"} ·{" "}
          {proposal.draft.unit_name}
        </span>
      </div>

      <div
        className="gm-movement-route-options"
        role="group"
        aria-label="Movement proposal mode"
      >
        <button
          type="button"
          className={`btn btn-sm ${
            !isClearAction && mode === "routine" ? "btn-amber" : "btn-secondary"
          }`}
          disabled={isBusy || !clockParseable}
          title={
            clockParseable
              ? "Switch to Mode 2 daily routine schedule"
              : "Custom calendar does not support clock routines"
          }
          onClick={() => {
            setAction("set");
            setMode("routine");
            setLocalError(null);
          }}
        >
          Daily Routine
        </button>
        <button
          type="button"
          className={`btn btn-sm ${
            !isClearAction && mode === "manual" ? "btn-amber" : "btn-secondary"
          }`}
          disabled={isBusy}
          onClick={() => {
            setAction("set");
            setMode("manual");
            setLocalError(null);
          }}
        >
          Manual Waypoints
        </button>
        <button
          type="button"
          className={`btn btn-sm ${
            isClearAction ? "btn-amber" : "btn-secondary"
          }`}
          disabled={isBusy}
          onClick={() => {
            setAction("clear");
            setLocalError(null);
          }}
        >
          Clear Plan
        </button>
      </div>

      {proposal.draft.rationale && !isHiddenRedacted && (
        <p className="gm-movement-proposal-rationale">
          {proposal.draft.rationale}
        </p>
      )}

      {isHiddenRedacted && (
        <div className="gm-movement-proposal-warning" role="status">
          <AlertTriangle size={13} />
          <span>
            Hidden or unrevealed stops were redacted in Player Mode. Review or
            replace redacted stops—or enable GM Mode—before applying.
          </span>
        </div>
      )}

      {proposal.validation_warning && (
        <div className="gm-movement-proposal-warning" role="status">
          <AlertTriangle size={13} />
          <span>{proposal.validation_warning}</span>
        </div>
      )}

      {isClearAction ? (
        <div className="gm-movement-clear-summary">
          {action === "clear_route"
            ? `Clearing the active Route returns ${proposal.draft.unit_name} to their underlying Routine.`
            : action === "clear_routine"
            ? `Clearing the underlying Routine removes recurring checkpoints for ${proposal.draft.unit_name}.`
            : action === "clear_appointments"
            ? `Clearing queued appointments removes one-time dated commitments for ${proposal.draft.unit_name} while preserving any Routine.`
            : `Clearing the schedule leaves ${proposal.draft.unit_name} stationary at their current location until assigned a new route or routine.`}
        </div>
      ) : mode === "routine" ? (
        <div className="gm-movement-clock-sections">
          {(appointments.length > 0 || routineEntries.length === 0) && (
            <AppointmentsSection
              compact
              unitLabel={proposal.draft.unit_name}
              appointments={appointments}
              worldTimestamp={worldTimestamp ?? null}
              clockParseable={clockParseable}
              locations={allowedLocations}
              isLocked={isBusy}
              draftMode={worldTimestamp === undefined}
              hasSecretRedacted={isHiddenRedacted}
              onChangeAppointments={(next) => {
                setAppointments(next);
                if (localError) setLocalError(null);
              }}
              onClearAppointments={() => {
                setAppointments([]);
                if (localError) setLocalError(null);
              }}
            />
          )}
          <RoutineStopsEditor
            unitLabel={proposal.draft.unit_name}
            entries={routineEntries}
            speedInput={speedInput}
            onChangeEntries={(next) => {
              setRoutineEntries(next);
              if (localError) setLocalError(null);
            }}
            onChangeSpeed={(raw) => {
              setSpeedInput(raw);
              if (localError) setLocalError(null);
            }}
            onBlurSpeed={() => setSpeedInput(String(clampedSpeed))}
            locations={allowedLocations}
            edges={visibleEdges}
            startLocationId={unitStartLocationId}
            disabled={isBusy}
            allowEmpty={true}
            hasSecretRedactedStops={isHiddenRedacted}
          />
        </div>
      ) : (
        <div className="gm-movement-waypoints-editor">
          {routeStops.length > 0 ? (
            <div className="gm-movement-waypoints-list">
              {routeStops.map((stop, idx) => {
                const isHidden = isSecretRoutineLocationId(stop.location_id);
                const locLabel = isHidden
                  ? "Hidden / Unrevealed Location"
                  : locNameById[stop.location_id] ?? stop.location_id;
                return (
                  <div
                    key={`${stop.location_id}-${idx}`}
                    className={`gm-movement-waypoint-row${
                      isHidden ? " gm-movement-waypoint-row--redacted" : ""
                    }`}
                  >
                    <span className="gm-movement-waypoint-idx">{idx + 1}.</span>
                    <span className="gm-movement-waypoint-name">
                      {locLabel}
                      {stop.label ? ` · ${stop.label}` : ""} ({formatLingerMinutes(stop.linger_minutes)})
                    </span>
                    <select
                      aria-label={`Waypoint ${idx + 1} linger`}
                      className="field-select"
                      style={{ width: "auto", fontSize: "0.72rem", padding: "2px 4px" }}
                      value={String(stop.linger_minutes)}
                      disabled={isBusy}
                      onChange={(e) => {
                        const mins = Number(e.target.value) || 0;
                        setRouteStops((prev) =>
                          prev.map((s, i) => (i === idx ? { ...s, linger_minutes: mins } : s))
                        );
                      }}
                    >
                      {Array.from(
                        new Set([
                          ...LINGER_PRESETS.map((p) => p.minutes),
                          Math.max(0, Math.min(10080, Math.round(stop.linger_minutes || 0))),
                        ])
                      )
                        .sort((a, b) => a - b)
                        .map((m) => (
                          <option key={m} value={String(m)}>
                            {formatLingerMinutes(m)}
                          </option>
                        ))}
                    </select>
                    <div className="gm-movement-waypoint-actions">
                      <button
                        type="button"
                        className="btn gm-movement-icon-btn"
                        disabled={isBusy || idx === 0}
                        aria-label={`Move waypoint ${idx + 1} up`}
                        onClick={() => handleMoveWaypoint(idx, -1)}
                      >
                        <ArrowUp size={11} />
                      </button>
                      <button
                        type="button"
                        className="btn gm-movement-icon-btn"
                        disabled={isBusy || idx === routeStops.length - 1}
                        aria-label={`Move waypoint ${idx + 1} down`}
                        onClick={() => handleMoveWaypoint(idx, 1)}
                      >
                        <ArrowDown size={11} />
                      </button>
                      <button
                        type="button"
                        className="btn gm-movement-icon-btn"
                        disabled={isBusy}
                        aria-label={`Remove waypoint ${idx + 1}`}
                        onClick={() => {
                          setRouteStops(routeStops.filter((_, i) => i !== idx));
                          if (localError) setLocalError(null);
                        }}
                      >
                        <X size={11} />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="gm-movement-empty-hint">No route stops staged yet.</div>
          )}

          {allowedLocations.length > 0 && (
            <div className="gm-movement-add-row">
              <select
                value={effectivePendingWaypointId}
                disabled={isBusy}
                aria-label="Select waypoint location"
                onChange={(e) => setPendingWaypointId(e.target.value)}
              >
                {allowedLocations.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn"
                disabled={isBusy || !effectivePendingWaypointId}
                onClick={() => {
                  if (!effectivePendingWaypointId) return;
                  setRouteStops([
                    ...routeStops,
                    { location_id: effectivePendingWaypointId, label: null, linger_minutes: clampedDwell },
                  ]);
                  if (localError) setLocalError(null);
                }}
              >
                <Plus size={12} />
                <span>Add Stop</span>
              </button>
            </div>
          )}

          <div className="gm-movement-route-options">
            <label className="gm-movement-checkbox-label">
              <input
                type="checkbox"
                checked={loop}
                disabled={isBusy}
                onChange={(e) => setLoop(e.target.checked)}
              />
              <span>Loop patrol</span>
            </label>
            {routeDepartureEligible && (
              <label
                className="gm-movement-checkbox-label"
                title="When checked, this unit leaves the current location on the very next turn along Stop 1"
              >
                <input
                  type="checkbox"
                  checked={departNextTurn}
                  disabled={isBusy}
                  onChange={(e) => setDepartNextTurn(e.target.checked)}
                />
                <span>Depart next turn</span>
              </label>
            )}
            <label className="gm-movement-inline-field">
              <span>Dwell (min)</span>
              <input
                type="number"
                min={0}
                max={10080}
                value={dwellMinutes}
                disabled={isBusy}
                onChange={(e) => setDwellMinutes(e.target.value)}
                onBlur={() => setDwellMinutes(String(clampedDwell))}
              />
            </label>
            <label className="gm-movement-inline-field">
              <span>Speed ×</span>
              <input
                type="number"
                min={0.25}
                max={10}
                step={0.05}
                value={speedInput}
                disabled={isBusy}
                onChange={(e) => setSpeedInput(e.target.value)}
                onBlur={() => setSpeedInput(String(clampedSpeed))}
              />
            </label>
          </div>
        </div>
      )}

      {(displayError || validationProblem) && (
        <div className="gm-codex-proposal-error" role="alert">
          {displayError || validationProblem}
        </div>
      )}

      <div className="gm-codex-proposal-footer">
        <button
          type="button"
          className="btn gm-codex-cancel-btn"
          disabled={isBusy}
          onClick={() => onCancel?.()}
        >
          Cancel
        </button>
        <button
          type="button"
          className="btn btn-amber gm-codex-confirm-btn"
          disabled={isBusy || Boolean(validationProblem)}
          onClick={handleConfirmClick}
        >
          {isBusy ? (
            <>
              <Loader2 size={13} className="spinning" />
              <span>Applying…</span>
            </>
          ) : (
            <>
              <CheckCircle2 size={13} />
              <span>
                {isClearAction ? "Confirm & Clear Plan" : "Confirm & Apply"}
              </span>
            </>
          )}
        </button>
      </div>
    </div>
  );
};
