import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Clock, Loader2, Plus, Route, Sparkles, X } from "lucide-react";
import type {
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  MovementPlan,
  MovementPlanMode,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  RoutineEntry,
} from "../../types";
import {
  buildRevealedEdgeSetAndPairs,
  computeNonSecretReachableLocationIds,
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isMovementEdgeRevealed,
  isSecretRoutineLocationId,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";
import { RoutineStopsEditor } from "./RoutineStopsEditor";

const EMPTY_IDS: string[] = [];

export interface MovementPlanEditorProps {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  currentLocationId: string;
  playerLocationId?: string;
  existingPlan?: MovementPlan | null;
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  isLocked?: boolean;
  worldTimestamp?: string | null;
  draftMode?: boolean;
  onDraftChange?: (plan: MovementPlanUpdatePayload | null) => void;
  onSave?: (payload: MovementPlanUpdatePayload) => void | Promise<void>;
  onSuggest?: (preferredMode: MovementPlanMode) => Promise<MovementPlanSuggestResponse>;
  onCancel?: () => void;
}

function hydrateOverrideKeys(overrides: MovementLinkOverride[] | undefined): Set<string> {
  const keys = new Set<string>();
  for (const ov of overrides ?? []) {
    keys.add(`${ov.from_location_id}->${ov.to_location_id}`);
    if (ov.bidirectional) {
      keys.add(`${ov.to_location_id}->${ov.from_location_id}`);
    }
  }
  return keys;
}

function collapseConsecutiveTargets(list: string[]): string[] {
  const collapsed: string[] = [];
  for (const id of list) {
    if (!id) continue;
    if (collapsed.length === 0 || collapsed[collapsed.length - 1] !== id) {
      collapsed.push(id);
    }
  }
  return collapsed;
}

function pickNextStopCandidate(targets: string[], allowed: LocationNode[]): string {
  const lastTarget = targets[targets.length - 1];
  return (
    allowed.find((l) => l.id !== lastTarget)?.id ??
    allowed[0]?.id ??
    ""
  );
}

export const MovementPlanEditor: React.FC<MovementPlanEditorProps> = ({
  unitKind,
  unitId,
  unitLabel,
  currentLocationId,
  playerLocationId,
  existingPlan,
  locations,
  edges,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  unlockLore = false,
  isLocked = false,
  worldTimestamp = null,
  draftMode = false,
  onDraftChange,
  onSave,
  onSuggest,
  onCancel,
}) => {
  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) map[loc.id] = loc.name;
    return map;
  }, [locations]);

  const reachableIds = useMemo(() => {
    if (unlockLore) return new Set(locations.map((l) => l.id));
    const startId =
      locations.find((l) => l.is_starting_location)?.id ?? locations[0]?.id ?? currentLocationId;
    return computeNonSecretReachableLocationIds(locations, edges, {
      startLocationId: startId,
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: playerLocationId ?? currentLocationId,
    });
  }, [
    locations,
    edges,
    revealedEdgeIds,
    visitedLocationIds,
    playerLocationId,
    currentLocationId,
    unlockLore,
  ]);

  const allowedDestinations = useMemo(
    () => locations.filter((l) => reachableIds.has(l.id)),
    [locations, reachableIds]
  );

  const initialTargets = useMemo(() => {
    const existing = collapseConsecutiveTargets(
      (existingPlan?.target_location_ids ?? []).filter((id) => reachableIds.has(id))
    );
    if (existing.length > 0) return existing;
    const fallback =
      allowedDestinations.find((l) => l.id !== currentLocationId)?.id ??
      allowedDestinations[0]?.id ??
      (reachableIds.has(currentLocationId) ? currentLocationId : "");
    return fallback ? [fallback] : [];
  }, [existingPlan, reachableIds, allowedDestinations, currentLocationId]);

  const clockParseable = useMemo(() => isWorldClockParseable(worldTimestamp), [worldTimestamp]);
  const initialPlanMode: MovementPlanMode =
    existingPlan?.mode === "routine" && clockParseable ? "routine" : "manual";

  const { initialVisibleRoutineEntries, hadRedactedRoutineStops } = useMemo(() => {
    const raw = existingPlan?.routine_entries ?? [];
    const visible: RoutineEntry[] = [];
    let redacted = false;
    for (const e of raw) {
      if (!unlockLore && (isSecretRoutineLocationId(e.location_id) || !reachableIds.has(e.location_id))) {
        redacted = true;
      } else if (allowedDestinations.some((loc) => loc.id === e.location_id)) {
        visible.push({
          target_time: normalizeRoutineHhmm(e.target_time) ?? e.target_time,
          location_id: e.location_id,
          label: e.label ?? null,
        });
      }
    }
    if (visible.length === 0 && allowedDestinations.length > 0 && raw.length === 0) {
      const defLoc =
        allowedDestinations.find((l) => l.id !== currentLocationId)?.id ??
        allowedDestinations[0].id;
      return {
        initialVisibleRoutineEntries: [{ target_time: "09:00", location_id: defLoc, label: null }],
        hadRedactedRoutineStops: redacted,
      };
    }
    return {
      initialVisibleRoutineEntries: sortRoutineEntries(visible),
      hadRedactedRoutineStops: redacted,
    };
  }, [existingPlan, reachableIds, allowedDestinations, currentLocationId]);

  const [mode, setMode] = useState<MovementPlanMode>(initialPlanMode);
  const [routineEntries, setRoutineEntries] = useState<RoutineEntry[]>(
    initialVisibleRoutineEntries
  );
  const [targetIds, setTargetIds] = useState<string[]>(initialTargets);
  const [nextAddStopId, setNextAddStopId] = useState<string>(() =>
    pickNextStopCandidate(initialTargets, allowedDestinations)
  );
  const [loop, setLoop] = useState<boolean>(
    Boolean(existingPlan?.loop && new Set(initialTargets).size >= 2)
  );
  const [dwellInput, setDwellInput] = useState<string>(
    String(existingPlan?.dwell_minutes ?? 0)
  );
  const [speedInput, setSpeedInput] = useState<string>(
    String(existingPlan?.unit_speed_modifier ?? 1.0)
  );
  const [bypassKeys, setBypassKeys] = useState<Set<string>>(() =>
    hydrateOverrideKeys(existingPlan?.bypass_blocked_links)
  );
  const [secretKeys, setSecretKeys] = useState<Set<string>>(() =>
    hydrateOverrideKeys(existingPlan?.known_secret_links)
  );
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const [suggestRationale, setSuggestRationale] = useState<string | null>(null);
  const suggestTokenRef = useRef(0);
  const syncSignature = JSON.stringify([
    unitId,
    existingPlan ?? null,
    currentLocationId,
    unlockLore,
    clockParseable,
  ]);
  const lastSyncSigRef = useRef<string>(syncSignature);

  useEffect(() => {
    if (lastSyncSigRef.current === syncSignature) return;
    lastSyncSigRef.current = syncSignature;
    suggestTokenRef.current += 1;
    setSuggesting(false);
    setSuggestError(null);
    setSuggestRationale(null);
    setMode(existingPlan?.mode === "routine" && clockParseable ? "routine" : "manual");
    setRoutineEntries(initialVisibleRoutineEntries);
    setTargetIds(initialTargets);
    setNextAddStopId(pickNextStopCandidate(initialTargets, allowedDestinations));
    setLoop(Boolean(existingPlan?.loop && new Set(initialTargets).size >= 2));
    setDwellInput(String(existingPlan?.dwell_minutes ?? 0));
    setSpeedInput(String(existingPlan?.unit_speed_modifier ?? 1.0));
    setBypassKeys(hydrateOverrideKeys(existingPlan?.bypass_blocked_links));
    setSecretKeys(hydrateOverrideKeys(existingPlan?.known_secret_links));
    setSaveError(null);
  }, [
    syncSignature,
    existingPlan,
    allowedDestinations,
    clockParseable,
    initialTargets,
    initialVisibleRoutineEntries,
  ]);

  const uniqueTargetCount = new Set(targetIds).size;
  useEffect(() => {
    if (uniqueTargetCount < 2 && loop) {
      setLoop(false);
    }
  }, [uniqueTargetCount, loop]);

  const { revealedIds: revEdgeIdSet, revealedPairs: revEdgePairs } = useMemo(
    () => buildRevealedEdgeSetAndPairs(edges, revealedEdgeIds),
    [edges, revealedEdgeIds]
  );

  const blockedEdges = useMemo(
    () =>
      edges.filter(
        (e) =>
          e.is_blocked &&
          (unlockLore ||
            (isMovementEdgeRevealed(e, revEdgeIdSet, revEdgePairs) &&
              reachableIds.has(e.from_location_id) &&
              reachableIds.has(e.to_location_id)))
      ),
    [edges, unlockLore, revEdgeIdSet, revEdgePairs, reachableIds]
  );
  const secretEdges = useMemo(
    () => (unlockLore ? edges.filter((e) => e.is_secret) : []),
    [edges, unlockLore]
  );

  const buildOverrides = (sourceEdges: LocationEdge[], keys: Set<string>): MovementLinkOverride[] => {
    const out: MovementLinkOverride[] = [];
    const seen = new Set<string>();
    for (const e of sourceEdges) {
      const k = `${e.from_location_id}->${e.to_location_id}`;
      if (keys.has(k) && !seen.has(k)) {
        seen.add(k);
        out.push({
          from_location_id: e.from_location_id,
          to_location_id: e.to_location_id,
          bidirectional: false,
        });
      }
    }
    return out;
  };

  const applyTargetsUpdate = (updater: (prev: string[]) => string[]) => {
    setTargetIds((prev) => {
      const next = collapseConsecutiveTargets(updater(prev));
      if (new Set(next).size < 2) setLoop(false);
      return next;
    });
  };

  const handleAddStop = () => {
    if (!nextAddStopId) return;
    applyTargetsUpdate((prev) => {
      if (prev.length > 0 && prev[prev.length - 1] === nextAddStopId) return prev;
      return [...prev, nextAddStopId];
    });
  };

  const handleMoveStop = (idx: number, dir: -1 | 1) => {
    const swapIdx = idx + dir;
    applyTargetsUpdate((prev) => {
      if (swapIdx < 0 || swapIdx >= prev.length) return prev;
      const copy = [...prev];
      const tmp = copy[idx];
      copy[idx] = copy[swapIdx];
      copy[swapIdx] = tmp;
      return copy;
    });
  };

  const parseDwellValue = (raw: string): number => {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return 0;
    return Math.max(0, Math.min(10080, Math.round(parsed)));
  };

  const parseSpeedValue = (raw: string): number => {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed) || parsed <= 0) return 1.0;
    return Math.max(0.25, Math.min(10, parsed));
  };

  const buildDraftPayload = useMemo((): MovementPlanUpdatePayload | null => {
    const effSpeed = parseSpeedValue(speedInput);
    if (mode === "routine") {
      if (!clockParseable) return null;
      const cleanRoutine = sortRoutineEntries(
        routineEntries.filter(
          (e) =>
            !isSecretRoutineLocationId(e.location_id) &&
            reachableIds.has(e.location_id) &&
            Boolean(normalizeRoutineHhmm(e.target_time))
        )
      ).map((e) => ({
        target_time: normalizeRoutineHhmm(e.target_time)!,
        location_id: e.location_id,
        label: e.label?.trim() || null,
      }));
      if (cleanRoutine.length === 0 || hasDuplicateRoutineTimes(cleanRoutine)) return null;
      return {
        clear: false,
        mode: "routine",
        routine_entries: cleanRoutine,
        unit_speed_modifier: effSpeed,
        bypass_blocked_links: buildOverrides(blockedEdges, bypassKeys),
        known_secret_links: unlockLore ? buildOverrides(secretEdges, secretKeys) : [],
      };
    }

    const cleanedTargets = collapseConsecutiveTargets(
      targetIds.filter((id) => reachableIds.has(id))
    );
    if (cleanedTargets.length === 0) return null;
    const effDwell = parseDwellValue(dwellInput);
    return {
      clear: false,
      mode: "manual",
      target_location_ids: cleanedTargets,
      loop: loop && new Set(cleanedTargets).size >= 2,
      dwell_minutes: effDwell,
      unit_speed_modifier: effSpeed,
      bypass_blocked_links: buildOverrides(blockedEdges, bypassKeys),
      known_secret_links: unlockLore ? buildOverrides(secretEdges, secretKeys) : [],
    };
  }, [
    mode,
    clockParseable,
    routineEntries,
    reachableIds,
    targetIds,
    loop,
    dwellInput,
    speedInput,
    blockedEdges,
    bypassKeys,
    unlockLore,
    secretEdges,
    secretKeys,
  ]);

  useEffect(() => {
    if (!draftMode || !onDraftChange) return;
    onDraftChange(buildDraftPayload);
  }, [draftMode, onDraftChange, buildDraftPayload]);

  const handleSubmit = async () => {
    if (!onSave || !buildDraftPayload) return;
    const effSpeed = parseSpeedValue(speedInput);
    setSpeedInput(String(effSpeed));
    if (buildDraftPayload.mode === "manual") {
      setDwellInput(String(parseDwellValue(dwellInput)));
    }
    setSaving(true);
    setSaveError(null);
    try {
      await onSave(buildDraftPayload);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    if (!onSave) return;
    setSaving(true);
    setSaveError(null);
    try {
      await onSave({ clear: true });
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const disabledAll = isLocked || saving || suggesting;

  const handleSuggest = async () => {
    if (!onSuggest || disabledAll) return;
    const reqToken = ++suggestTokenRef.current;
    setSuggesting(true);
    setSuggestError(null);
    setSuggestRationale(null);
    try {
      const res = await onSuggest(mode);
      if (suggestTokenRef.current !== reqToken) return;
      const nextMode: MovementPlanMode =
        res.mode === "routine" && clockParseable && (res.routine_entries?.length ?? 0) > 0
          ? "routine"
          : "manual";
      if (nextMode === "routine") {
        const cleanedRoutine = sortRoutineEntries(
          (res.routine_entries ?? [])
            .filter(
              (e) =>
                !isSecretRoutineLocationId(e.location_id) &&
                reachableIds.has(e.location_id) &&
                Boolean(normalizeRoutineHhmm(e.target_time))
            )
            .map((e) => ({
              target_time: normalizeRoutineHhmm(e.target_time)!,
              location_id: e.location_id,
              label: e.label ?? null,
            }))
        );
        if (cleanedRoutine.length > 0) {
          setMode("routine");
          setRoutineEntries(cleanedRoutine);
          setSpeedInput(String(res.unit_speed_modifier ?? 1.0));
          setSuggestRationale(res.rationale?.trim() || null);
          return;
        }
      }
      const cleanedTargets = collapseConsecutiveTargets(
        (res.target_location_ids ?? []).filter((id) => reachableIds.has(id))
      );
      if (cleanedTargets.length > 0) {
        setMode("manual");
        setTargetIds(cleanedTargets);
        setNextAddStopId(pickNextStopCandidate(cleanedTargets, allowedDestinations));
        setLoop(Boolean(res.loop && new Set(cleanedTargets).size >= 2));
        setDwellInput(String(res.dwell_minutes ?? 0));
        setSpeedInput(String(res.unit_speed_modifier ?? 1.0));
        setSuggestRationale(res.rationale?.trim() || null);
      } else {
        setSuggestError("Suggested stops were outside reachable locations.");
      }
    } catch (err) {
      if (suggestTokenRef.current === reqToken) {
        setSuggestError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (suggestTokenRef.current === reqToken) {
        setSuggesting(false);
      }
    }
  };
  const canAddStop =
    Boolean(nextAddStopId) &&
    targetIds[targetIds.length - 1] !== nextAddStopId;
  const headingLabel =
    unitKind === "solo"
      ? `${unitLabel} — Autonomous Solo Route`
      : `${unitLabel} — Group Route`;

  return (
    <div
      className="movement-plan-editor"
      data-unit-kind={unitKind}
      data-unit-id={unitId}
    >
      <div className="movement-plan-editor-header">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600, fontSize: "0.78rem" }}>
          <Route size={13} />
          <span>{headingLabel}</span>
        </span>
        <div className="movement-plan-editor-header-actions">
          {onSuggest && (
            <button
              type="button"
              className="btn movement-suggest-wand-btn"
              disabled={disabledAll}
              onClick={() => void handleSuggest()}
              title="Suggest a grounded Route or Daily Routine using Clerk"
            >
              {suggesting ? (
                <Loader2 size={12} className="spinning" />
              ) : (
                <Sparkles size={12} />
              )}
              <span>{suggesting ? "Suggesting…" : "Suggest Route/Routine"}</span>
            </button>
          )}
          {onCancel && (
            <button
              type="button"
              className="btn"
              style={{ padding: "2px 4px" }}
              aria-label="Close route editor"
              onClick={onCancel}
            >
              <X size={13} />
            </button>
          )}
        </div>
      </div>

      {suggestError && (
        <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
          {suggestError}
        </div>
      )}

      {suggestRationale && (
        <div className="movement-suggest-rationale">
          {suggestRationale}
        </div>
      )}

      {saveError && (
        <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
          {saveError}
        </div>
      )}

      <div className="movement-mode-switcher" role="tablist" aria-label="Movement mode">
        <button
          type="button"
          role="tab"
          aria-selected={mode === "manual"}
          className={`btn btn-secondary movement-mode-tab ${mode === "manual" ? "movement-mode-tab--active" : ""}`}
          disabled={disabledAll}
          onClick={() => setMode("manual")}
        >
          <Route size={12} />
          <span>Manual Waypoints</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "routine"}
          className={`btn btn-secondary movement-mode-tab ${mode === "routine" ? "movement-mode-tab--active" : ""}`}
          disabled={disabledAll || !clockParseable}
          title={
            clockParseable
              ? "Follow a daily HH:MM schedule"
              : "Requires a canonical YYYY-MM-DD HH:MM world clock"
          }
          onClick={() => setMode("routine")}
        >
          <Clock size={12} />
          <span>Daily Clock Routine</span>
        </button>
      </div>
      {!clockParseable && (
        <div className="movement-clock-lock-note">
          Custom world clock does not use standard YYYY-MM-DD HH:MM times — Manual Waypoints remain
          active.
        </div>
      )}

      {mode === "routine" && clockParseable ? (
        <RoutineStopsEditor
          unitLabel={unitLabel}
          entries={routineEntries}
          speedInput={speedInput}
          onChangeEntries={setRoutineEntries}
          onChangeSpeed={setSpeedInput}
          onBlurSpeed={() => setSpeedInput(String(parseSpeedValue(speedInput)))}
          locations={allowedDestinations}
          edges={edges}
          startLocationId={currentLocationId}
          bypassBlockedLinks={buildOverrides(blockedEdges, bypassKeys)}
          knownSecretLinks={unlockLore ? buildOverrides(secretEdges, secretKeys) : []}
          disabled={disabledAll}
          allowEmpty={false}
          hasSecretRedactedStops={hadRedactedRoutineStops}
        />
      ) : (
        <>
          <div className="movement-stops-list">
        {targetIds.map((stopId, idx) => (
          <div key={`${stopId}-${idx}`} className="movement-stop-row">
            <span className="movement-stop-index">{idx + 1}.</span>
            <select
              aria-label={`Stop ${idx + 1} for ${unitLabel}`}
              className="field-select"
              value={stopId}
              disabled={disabledAll}
              onChange={(e) => {
                const val = e.target.value;
                applyTargetsUpdate((prev) => prev.map((x, i) => (i === idx ? val : x)));
              }}
              style={{ flex: 1, fontSize: "0.75rem", padding: "4px 6px" }}
            >
              {allowedDestinations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabledAll || idx === 0}
              onClick={() => handleMoveStop(idx, -1)}
              aria-label="Move stop up"
              style={{ padding: "3px 5px" }}
            >
              <ArrowUp size={11} />
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={disabledAll || idx === targetIds.length - 1}
              onClick={() => handleMoveStop(idx, 1)}
              aria-label="Move stop down"
              style={{ padding: "3px 5px" }}
            >
              <ArrowDown size={11} />
            </button>
            {targetIds.length > 1 && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={disabledAll}
                onClick={() =>
                  applyTargetsUpdate((prev) => prev.filter((_, i) => i !== idx))
                }
                aria-label="Remove stop"
                style={{ padding: "3px 5px" }}
              >
                <X size={11} />
              </button>
            )}
          </div>
        ))}
      </div>

      <div className="movement-add-stop-row">
        <select
          aria-label={`Add destination for ${unitLabel}`}
          className="field-select"
          value={nextAddStopId}
          disabled={disabledAll || allowedDestinations.length === 0}
          onChange={(e) => setNextAddStopId(e.target.value)}
          style={{ flex: 1, fontSize: "0.75rem", padding: "4px 6px" }}
        >
          {allowedDestinations.map((loc) => (
            <option key={loc.id} value={loc.id}>
              {loc.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={disabledAll || !canAddStop}
          onClick={handleAddStop}
          style={{ fontSize: "0.73rem", padding: "4px 8px" }}
        >
          <Plus size={12} />
          <span>Add Stop</span>
        </button>
      </div>

      <div className="movement-controls-grid">
        <label className="movement-checkbox-label">
          <input
            type="checkbox"
            checked={loop && uniqueTargetCount >= 2}
            disabled={disabledAll || uniqueTargetCount < 2}
            onChange={(e) => setLoop(e.target.checked)}
          />
          <span>
            Loop patrol{uniqueTargetCount < 2 ? " (needs 2+ distinct stops)" : ""}
          </span>
        </label>

        <label className="movement-number-label">
          <span>Dwell (min):</span>
          <input
            type="number"
            min={0}
            max={10080}
            step={1}
            className="field-input"
            value={dwellInput}
            disabled={disabledAll}
            onChange={(e) => setDwellInput(e.target.value)}
            onBlur={() => setDwellInput(String(parseDwellValue(dwellInput)))}
            style={{ width: 68, fontSize: "0.74rem", padding: "3px 6px" }}
          />
        </label>

        <label className="movement-number-label">
          <span>Speed (×):</span>
          <input
            type="number"
            min={0.25}
            max={10}
            step={0.25}
            className="field-input"
            value={speedInput}
            disabled={disabledAll}
            onChange={(e) => setSpeedInput(e.target.value)}
            onBlur={() => setSpeedInput(String(parseSpeedValue(speedInput)))}
            style={{ width: 64, fontSize: "0.74rem", padding: "3px 6px" }}
          />
        </label>
      </div>
        </>
      )}

      {blockedEdges.length > 0 && (
        <div className="movement-overrides-box">
          <div style={{ fontSize: "0.71rem", color: "var(--text-secondary)", fontWeight: 600 }}>
            Bypass blocked passages:
          </div>
          <div className="movement-override-chips">
            {blockedEdges.map((e) => {
              const k = `${e.from_location_id}->${e.to_location_id}`;
              const fromName = locNameById[e.from_location_id] || e.from_location_id;
              const toName = locNameById[e.to_location_id] || e.to_location_id;
              return (
                <label key={`${e.id}-${k}`} className="party-checkbox-chip">
                  <input
                    type="checkbox"
                    checked={bypassKeys.has(k)}
                    disabled={disabledAll}
                    onChange={() =>
                      setBypassKeys((prev) => {
                        const nxt = new Set(prev);
                        if (nxt.has(k)) nxt.delete(k);
                        else nxt.add(k);
                        return nxt;
                      })
                    }
                  />
                  <span>
                    {fromName} → {toName}
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      {unlockLore && secretEdges.length > 0 && (
        <div className="movement-overrides-box">
          <div style={{ fontSize: "0.71rem", color: "var(--accent-amber)", fontWeight: 600 }}>
            [GM] Known secret links:
          </div>
          <div className="movement-override-chips">
            {secretEdges.map((e) => {
              const k = `${e.from_location_id}->${e.to_location_id}`;
              const fromName = locNameById[e.from_location_id] || e.from_location_id;
              const toName = locNameById[e.to_location_id] || e.to_location_id;
              return (
                <label key={`${e.id}-${k}`} className="party-checkbox-chip">
                  <input
                    type="checkbox"
                    checked={secretKeys.has(k)}
                    disabled={disabledAll}
                    onChange={() =>
                      setSecretKeys((prev) => {
                        const nxt = new Set(prev);
                        if (nxt.has(k)) nxt.delete(k);
                        else nxt.add(k);
                        return nxt;
                      })
                    }
                  />
                  <span>
                    {fromName} → {toName}
                  </span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      {!draftMode && (
        <div className="movement-editor-actions">
          {existingPlan && (
            <button
              type="button"
              className="btn party-btn-danger-outline"
              disabled={disabledAll}
              onClick={() => void handleClear()}
              style={{ fontSize: "0.73rem", padding: "4px 9px" }}
            >
              Clear Route
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary"
            disabled={
              disabledAll ||
              (mode === "routine"
                ? !clockParseable ||
                  routineEntries.length === 0 ||
                  hasDuplicateRoutineTimes(routineEntries) ||
                  hasInvalidRoutineTimes(routineEntries)
                : targetIds.length === 0)
            }
            onClick={() => void handleSubmit()}
            style={{ fontSize: "0.73rem", padding: "4px 10px" }}
          >
            Save Route
          </button>
        </div>
      )}
    </div>
  );
};
