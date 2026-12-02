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
  CharacterStateSnapshot,
  GmMovementPlanAction,
  GmMovementPlanProposalDraft,
  GmMovementProposal,
  LocationEdge,
  LocationNode,
  MovementPlanMode,
  PartyRecord,
  RoutineEntry,
} from "../../types";
import {
  computeNonSecretReachableLocationIds,
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isSecretRoutineLocationId,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";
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
  const [action, setAction] = useState<GmMovementPlanAction>(proposal.draft.action);
  const [mode, setMode] = useState<MovementPlanMode>(proposal.draft.mode);
  const [targetLocationIds, setTargetLocationIds] = useState<string[]>(
    proposal.draft.target_location_ids ?? []
  );
  const [routineEntries, setRoutineEntries] = useState<RoutineEntry[]>(
    proposal.draft.routine_entries ?? []
  );
  const [loop, setLoop] = useState<boolean>(Boolean(proposal.draft.loop));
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
    setTargetLocationIds(proposal.draft.target_location_ids ?? []);
    setRoutineEntries(proposal.draft.routine_entries ?? []);
    setLoop(Boolean(proposal.draft.loop));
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
    const lastId = targetLocationIds[targetLocationIds.length - 1];
    return (
      allowedLocations.find((l) => l.id !== lastId)?.id ??
      allowedLocations[0]?.id ??
      ""
    );
  }, [pendingWaypointId, allowedLocationIds, allowedLocations, targetLocationIds]);

  if (proposal.status === "confirmed") {
    return (
      <div className="gm-codex-proposal-card gm-codex-proposal-card--confirmed gm-movement-proposal-card">
        <div className="gm-codex-proposal-status-row">
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
          <span className="gm-codex-proposal-status-text">
            {proposal.draft.action === "clear"
              ? "Cleared movement plan"
              : proposal.draft.mode === "routine"
                ? "Applied daily routine"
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

  const isClearAction = action === "clear";
  const hasSecretStopsInDraft =
    !isClearAction &&
    (routineEntries.some(
      (e) =>
        isSecretRoutineLocationId(e.location_id) ||
        (!unlockLore &&
          visibleLocations.length > 0 &&
          !allowedLocationIds.has(e.location_id))
    ) ||
      targetLocationIds.some(
        (id) =>
          isSecretRoutineLocationId(id) ||
          (!unlockLore &&
            visibleLocations.length > 0 &&
            !allowedLocationIds.has(id))
      ));
  const isHiddenRedacted = Boolean(
    !unlockLore && (proposal.has_hidden_secret_stops || hasSecretStopsInDraft)
  );

  const parsedSpeedNum = Number(speedInput);
  const clampedSpeed = Number.isFinite(parsedSpeedNum) && parsedSpeedNum > 0
    ? Math.max(0.25, Math.min(10, Math.round(parsedSpeedNum * 100) / 100))
    : 1.0;

  const parsedDwellNum = Number(dwellMinutes);
  const clampedDwell = Number.isFinite(parsedDwellNum) && parsedDwellNum >= 0
    ? Math.max(0, Math.min(10080, Math.round(parsedDwellNum)))
    : 0;

  let validationProblem: string | null = null;
  if (!isClearAction) {
    if (hasSecretStopsInDraft) {
      validationProblem =
        "Draft references hidden/unrevealed locations. Replace or remove redacted stops (or enable GM Mode) before applying.";
    } else if (mode === "routine") {
      if (routineEntries.length === 0) {
        validationProblem = "At least 1 daily routine stop is required.";
      } else if (hasInvalidRoutineTimes(routineEntries)) {
        validationProblem = "All routine stop times must be valid 24-hour HH:MM values.";
      } else if (hasDuplicateRoutineTimes(routineEntries)) {
        validationProblem = "Duplicate routine stop times are not allowed.";
      }
    } else if (targetLocationIds.length === 0) {
      validationProblem = "At least 1 waypoint location is required.";
    }
  }

  const displayError = error || localError;

  const handleMoveWaypoint = (idx: number, delta: -1 | 1) => {
    const nextIdx = idx + delta;
    if (nextIdx < 0 || nextIdx >= targetLocationIds.length) return;
    const copy = [...targetLocationIds];
    const tmp = copy[idx];
    copy[idx] = copy[nextIdx];
    copy[nextIdx] = tmp;
    setTargetLocationIds(copy);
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
      !isClearAction && mode === "routine"
        ? sortRoutineEntries(
            routineEntries.map((entry) => ({
              target_time: normalizeRoutineHhmm(entry.target_time) ?? entry.target_time.trim(),
              location_id: entry.location_id,
              label: entry.label?.trim() ? entry.label.trim() : null,
            }))
          )
        : [];
    const cleanedWaypoints =
      !isClearAction && mode === "manual" ? [...targetLocationIds] : [];
    onConfirm?.({
      ...proposal.draft,
      action,
      mode: !isClearAction ? mode : proposal.draft.mode,
      target_location_ids: cleanedWaypoints,
      routine_entries: cleanedRoutine,
      loop: !isClearAction && mode === "manual" ? loop : false,
      dwell_minutes: !isClearAction && mode === "manual" ? clampedDwell : 0,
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
            {isClearAction
              ? "Proposed Movement Plan Removal"
              : mode === "routine"
                ? "Proposed Daily Routine"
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
          Clearing the active movement plan leaves{" "}
          <strong>{proposal.draft.unit_name}</strong> stationary at their current
          location until assigned a new route or schedule.
        </div>
      ) : mode === "routine" ? (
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
      ) : (
        <div className="gm-movement-waypoints-editor">
          {targetLocationIds.length > 0 ? (
            <div className="gm-movement-waypoints-list">
              {targetLocationIds.map((locId, idx) => {
                const isHidden = isSecretRoutineLocationId(locId);
                const locLabel = isHidden
                  ? "Hidden / Unrevealed Location"
                  : locNameById[locId] ?? locId;
                return (
                  <div
                    key={`${locId}-${idx}`}
                    className={`gm-movement-waypoint-row${
                      isHidden ? " gm-movement-waypoint-row--redacted" : ""
                    }`}
                  >
                    <span className="gm-movement-waypoint-idx">{idx + 1}.</span>
                    <span className="gm-movement-waypoint-name">{locLabel}</span>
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
                        disabled={isBusy || idx === targetLocationIds.length - 1}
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
                          setTargetLocationIds(
                            targetLocationIds.filter((_, i) => i !== idx)
                          );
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
            <div className="gm-movement-empty-hint">No waypoints staged yet.</div>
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
                  setTargetLocationIds([
                    ...targetLocationIds,
                    effectivePendingWaypointId,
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
