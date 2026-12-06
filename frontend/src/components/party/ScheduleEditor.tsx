import React, { useEffect, useMemo, useRef, useState } from "react";
import { CalendarClock, Loader2, Save, Sparkles, Trash2 } from "lucide-react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  MovementPlan,
  MovementPlanMode,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  RouteStop,
  RoutineEntry,
} from "../../types";
import {
  computeNonSecretReachableLocationIds,
  hasInvalidRoutineTimes,
  isSecretRoutineLocationId,
  isWorldClockParseable,
} from "../../utils/movementHelpers";
import {
  findRoutineScheduleOverlaps,
  getRouteStopsFromPlan,
  sortRoutineEntriesWithDays,
} from "../../utils/scheduleHelpers";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { RouteStopsTable } from "./RouteStopsTable";
import { RoutineStopsEditor } from "./RoutineStopsEditor";
import { ScheduleStatusStrip } from "./ScheduleStatusStrip";
import { TravelSettingsPanel } from "./TravelSettingsPanel";

const EMPTY_CONTAINERS: LocationContainer[] = [];
const EMPTY_IDS: string[] = [];

export interface ScheduleSaveResult {
  ok: boolean;
  error?: string;
}

export interface ScheduleEditorProps {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  currentLocationId: string;
  playerLocationId?: string;
  existingPlan?: MovementPlan | null;
  locations: LocationNode[];
  containers?: LocationContainer[];
  edges: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  isLocked?: boolean;
  worldTimestamp?: string | null;
  draftMode?: boolean;
  warningBanner?: React.ReactNode;
  saveHandleRef?: React.MutableRefObject<(() => Promise<ScheduleSaveResult>) | null>;
  onClickCurrentLocation?: () => void;
  onDirtyChange?: (dirty: boolean) => void;
  onDraftChange?: (plan: MovementPlanUpdatePayload | null) => void;
  onSave?: (payload: MovementPlanUpdatePayload) => void | Promise<void>;
  onSuggest?: (
    preferredMode: MovementPlanMode,
    preferredLayer?: "routine" | "route"
  ) => Promise<MovementPlanSuggestResponse>;
  onCancel?: () => void;
}

type ActivePickerState =
  | { kind: "routine"; initialLocId: string; onSelect: (locId: string) => void }
  | { kind: "route_single"; stopIdx: number }
  | { kind: "route_multi" }
  | null;

function edgeOverrideExists(list: MovementLinkOverride[], e: LocationEdge): boolean {
  return list.some(
    (ov) =>
      (ov.from_location_id === e.from_location_id && ov.to_location_id === e.to_location_id) ||
      (ov.bidirectional &&
        ov.from_location_id === e.to_location_id &&
        ov.to_location_id === e.from_location_id)
  );
}

export const ScheduleEditor: React.FC<ScheduleEditorProps> = ({
  unitKind: _unitKind,
  unitId,
  unitLabel,
  currentLocationId,
  playerLocationId,
  existingPlan,
  locations,
  containers = EMPTY_CONTAINERS,
  edges,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  unlockLore = false,
  isLocked = false,
  worldTimestamp = null,
  draftMode = false,
  warningBanner,
  saveHandleRef,
  onClickCurrentLocation,
  onDirtyChange,
  onDraftChange,
  onSave,
  onSuggest,
  onCancel,
}) => {
  const clockParseable = useMemo(
    () => (draftMode ? true : isWorldClockParseable(worldTimestamp)),
    [draftMode, worldTimestamp]
  );

  const hydrateState = (plan: MovementPlan | null | undefined) => ({
    routine: sortRoutineEntriesWithDays(plan?.routine_entries ?? []),
    route: getRouteStopsFromPlan(plan),
    loop: Boolean(plan?.loop),
    speed: String(plan?.unit_speed_modifier ?? 1.0),
    secret: [...(plan?.known_secret_links ?? [])],
    blocked: [...(plan?.bypass_blocked_links ?? [])],
  });

  const [routineEntries, setRoutineEntries] = useState<RoutineEntry[]>(
    () => hydrateState(existingPlan).routine
  );
  const [routeStops, setRouteStops] = useState<RouteStop[]>(
    () => hydrateState(existingPlan).route
  );
  const [loop, setLoop] = useState<boolean>(() => Boolean(existingPlan?.loop));
  const [speedInput, setSpeedInput] = useState<string>(
    () => String(existingPlan?.unit_speed_modifier ?? 1.0)
  );
  const [knownSecretLinks, setKnownSecretLinks] = useState<MovementLinkOverride[]>(
    () => existingPlan?.known_secret_links ?? []
  );
  const [bypassBlockedLinks, setBypassBlockedLinks] = useState<MovementLinkOverride[]>(
    () => existingPlan?.bypass_blocked_links ?? []
  );
  const [saving, setSaving] = useState(false);
  const [suggestingLayer, setSuggestingLayer] = useState<"routine" | "route" | null>(null);
  const [suggestRationale, setSuggestRationale] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [pickerState, setPickerState] = useState<ActivePickerState>(null);

  const prevIdentityRef = useRef<string>("");
  const serializedPlan = useMemo(() => JSON.stringify(existingPlan ?? null), [existingPlan]);
  const currentIdentity = `${unitId}::${serializedPlan}`;

  useEffect(() => {
    if (prevIdentityRef.current === currentIdentity) return;
    prevIdentityRef.current = currentIdentity;
    const h = hydrateState(existingPlan);
    setRoutineEntries(h.routine);
    setRouteStops(h.route);
    setLoop(h.loop);
    setSpeedInput(h.speed);
    setKnownSecretLinks(h.secret);
    setBypassBlockedLinks(h.blocked);
    setSuggestRationale(null);
    setErrorMsg(null);
  }, [currentIdentity, existingPlan]);

  const playerReachableIds = useMemo(() => {
    if (unlockLore) return undefined;
    return computeNonSecretReachableLocationIds(locations, edges, {
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: playerLocationId,
    });
  }, [unlockLore, locations, edges, playerLocationId, revealedEdgeIds, visitedLocationIds]);

  const allowedLocations = useMemo(() => {
    if (!playerReachableIds) return locations;
    return locations.filter((l) => playerReachableIds.has(l.id));
  }, [locations, playerReachableIds]);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const currentLoc = useMemo(
    () => locations.find((l) => l.id === currentLocationId) ?? null,
    [locations, currentLocationId]
  );

  const parsedSpeed = useMemo(() => {
    const num = Number(speedInput);
    if (!Number.isFinite(num)) return 1.0;
    return Math.round(Math.max(0.25, Math.min(10, num)) * 100) / 100;
  }, [speedInput]);

  const isDirty = useMemo(() => {
    if (draftMode) return false;
    const baseline = hydrateState(existingPlan);
    const snapCurrent = JSON.stringify({
      routine: routineEntries,
      route: routeStops,
      loop,
      speed: parsedSpeed,
      secret: knownSecretLinks,
      blocked: bypassBlockedLinks,
    });
    const snapBaseline = JSON.stringify({
      routine: baseline.routine,
      route: baseline.route,
      loop: baseline.loop,
      speed: Number(baseline.speed) || 1.0,
      secret: baseline.secret,
      blocked: baseline.blocked,
    });
    return snapCurrent !== snapBaseline;
  }, [draftMode, existingPlan, routineEntries, routeStops, loop, parsedSpeed, knownSecretLinks, bypassBlockedLinks]);

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  const buildValidatedPayload = (): MovementPlanUpdatePayload | null => {
    const visibleRoutine = routineEntries
      .filter((e) => !isSecretRoutineLocationId(e.location_id))
      .map((e) => ({ ...e, label: e.label?.trim() || null }));
    const visibleStops = routeStops
      .filter((s) => !isSecretRoutineLocationId(s.location_id))
      .map((s) => ({ ...s, label: s.label?.trim() || null }));
    if (visibleRoutine.length === 0 && visibleStops.length === 0) {
      return null;
    }
    const cleanTargetIds = visibleStops.map((s) => s.location_id);
    const effLoop = Boolean(loop && new Set(cleanTargetIds).size >= 2);
    return {
      mode: visibleStops.length > 0 ? "manual" : "routine",
      route_stops: visibleStops,
      target_location_ids: cleanTargetIds,
      routine_entries: visibleRoutine.length > 0 ? sortRoutineEntriesWithDays(visibleRoutine) : [],
      loop: effLoop,
      dwell_minutes: visibleStops[0]?.linger_minutes ?? 0,
      unit_speed_modifier: parsedSpeed,
      known_secret_links: unlockLore ? knownSecretLinks : [],
      bypass_blocked_links: bypassBlockedLinks,
    };
  };

  useEffect(() => {
    if (!draftMode || !onDraftChange) return;
    if (hasInvalidRoutineTimes(routineEntries) || findRoutineScheduleOverlaps(routineEntries).size > 0) {
      onDraftChange(null);
      return;
    }
    onDraftChange(buildValidatedPayload());
  }, [draftMode, onDraftChange, routineEntries, routeStops, loop, parsedSpeed, knownSecretLinks, bypassBlockedLinks]);

  const handleToggleOverride = (
    list: MovementLinkOverride[],
    setList: React.Dispatch<React.SetStateAction<MovementLinkOverride[]>>,
    edge: LocationEdge
  ) => {
    const exists = edgeOverrideExists(list, edge);
    if (exists) {
      setList(
        list.filter(
          (ov) =>
            !(
              (ov.from_location_id === edge.from_location_id && ov.to_location_id === edge.to_location_id) ||
              (ov.bidirectional &&
                ov.from_location_id === edge.to_location_id &&
                ov.to_location_id === edge.from_location_id)
            )
        )
      );
    } else {
      setList([
        ...list,
        { from_location_id: edge.from_location_id, to_location_id: edge.to_location_id, bidirectional: true },
      ]);
    }
  };

  const handleDiscard = () => {
    const h = hydrateState(existingPlan);
    setRoutineEntries(h.routine);
    setRouteStops(h.route);
    setLoop(h.loop);
    setSpeedInput(h.speed);
    setKnownSecretLinks(h.secret);
    setBypassBlockedLinks(h.blocked);
    setErrorMsg(null);
    onCancel?.();
  };

  const handleSave = async (): Promise<ScheduleSaveResult> => {
    if (!onSave) {
      return { ok: false, error: "Schedule saving is unavailable right now." };
    }
    if (isLocked) {
      const msg = "Wait for the active turn to finish before saving the schedule.";
      setErrorMsg(msg);
      return { ok: false, error: msg };
    }
    if (routineEntries.length > 0) {
      if (hasInvalidRoutineTimes(routineEntries)) {
        const msg = "Every Routine stop must have a valid HH:MM time.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      }
      if (findRoutineScheduleOverlaps(routineEntries).size > 0) {
        const msg = "Resolve overlapping weekday/time entries in Routine before saving.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      }
    }
    const visibleStops = routeStops.filter((s) => !isSecretRoutineLocationId(s.location_id));
    const visibleRoutine = routineEntries.filter((e) => !isSecretRoutineLocationId(e.location_id));
    if (visibleStops.length === 0 && visibleRoutine.length === 0) {
      if (!existingPlan) {
        const msg = "Add at least one Routine or Route stop before saving.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      }
      setSaving(true);
      setErrorMsg(null);
      try {
        await onSave({ clear: true });
        return { ok: true };
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to clear schedule.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      } finally {
        setSaving(false);
      }
    }

    const hadRoute = getRouteStopsFromPlan(existingPlan).length > 0;
    const hadRoutine = (existingPlan?.routine_entries?.length ?? 0) > 0;
    const payload = buildValidatedPayload();
    if (!payload) {
      const msg = "Add at least one Routine or Route stop before saving.";
      setErrorMsg(msg);
      return { ok: false, error: msg };
    }
    setSaving(true);
    setErrorMsg(null);
    try {
      await onSave({
        ...payload,
        clear_route: visibleStops.length === 0 && hadRoute,
        clear_routine: visibleRoutine.length === 0 && hadRoutine,
      });
      setRoutineEntries(payload.routine_entries ?? []);
      setRouteStops(payload.route_stops ?? []);
      return { ok: true };
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to save schedule.";
      setErrorMsg(msg);
      return { ok: false, error: msg };
    } finally {
      setSaving(false);
    }
  };

  const latestSaveRef = useRef(handleSave);
  latestSaveRef.current = handleSave;
  useEffect(() => {
    if (!saveHandleRef) return;
    const runner = () => latestSaveRef.current();
    saveHandleRef.current = runner;
    return () => {
      if (saveHandleRef.current === runner) {
        saveHandleRef.current = null;
      }
    };
  }, [saveHandleRef]);

  const handleSuggestLayer = async (layer: "routine" | "route") => {
    if (!onSuggest || isLocked) return;
    setSuggestingLayer(layer);
    setErrorMsg(null);
    try {
      const res = await onSuggest(layer === "routine" ? "routine" : "manual", layer);
      if (layer === "routine" && res.routine_entries.length > 0) {
        setRoutineEntries(sortRoutineEntriesWithDays(res.routine_entries));
      } else {
        const nextStops: RouteStop[] =
          res.route_stops && res.route_stops.length > 0
            ? res.route_stops
            : res.target_location_ids.map((id) => ({
                location_id: id,
                label: null,
                linger_minutes: res.dwell_minutes ?? 0,
              }));
        if (nextStops.length > 0) {
          setRouteStops(nextStops);
          setLoop(Boolean(res.loop));
        }
      }
      if (res.unit_speed_modifier) setSpeedInput(String(res.unit_speed_modifier));
      if (res.rationale) setSuggestRationale(res.rationale);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Could not suggest schedule.");
    } finally {
      setSuggestingLayer(null);
    }
  };

  const hasSecretRoutine = routineEntries.some((e) => isSecretRoutineLocationId(e.location_id));

  const hasValidationBlockers =
    routineEntries.length > 0 &&
    (hasInvalidRoutineTimes(routineEntries) || findRoutineScheduleOverlaps(routineEntries).size > 0);

  return (
    <div className="schedule-editor">
      {warningBanner}

      <ScheduleStatusStrip
        currentLocationId={currentLocationId}
        currentLocation={currentLoc}
        worldTimestamp={worldTimestamp}
        existingPlan={existingPlan}
        edges={edges}
        locNameById={locNameById}
        allowedLocationIds={playerReachableIds}
        onClickLocation={onClickCurrentLocation}
      />

      {suggestRationale && (
        <div className="schedule-ai-rationale">
          <Sparkles size={12} />
          <span>{suggestRationale}</span>
        </div>
      )}

      {/* Section 1: Daily / Recurring Routine */}
      <section className="schedule-section" aria-label={`Routine for ${unitLabel}`}>
        <div className="schedule-section-header">
          <div className="schedule-section-title-group">
            <CalendarClock size={14} />
            <h4>Routine</h4>
            <span className="schedule-section-subtitle">
              {clockParseable
                ? "Daily & weekday checkpoints · resumes automatically after any Route"
                : "Requires a YYYY-MM-DD HH:MM world clock"}
            </span>
          </div>
          <div className="schedule-section-actions">
            {onSuggest && clockParseable && (
              <button
                type="button"
                className="btn btn-ai-assist btn-sm"
                disabled={isLocked || Boolean(suggestingLayer) || allowedLocations.length === 0}
                onClick={() => handleSuggestLayer("routine")}
              >
                {suggestingLayer === "routine" ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} />}
                <span>AI Suggest</span>
              </button>
            )}
            {routineEntries.length > 0 && (
              <button
                type="button"
                className="btn btn-secondary btn-sm btn-danger-subtle"
                disabled={isLocked}
                onClick={() => setRoutineEntries([])}
              >
                <Trash2 size={11} />
                <span>Clear Routine</span>
              </button>
            )}
          </div>
        </div>

        {clockParseable ? (
          <RoutineStopsEditor
            unitLabel={unitLabel}
            entries={routineEntries}
            speedInput={speedInput}
            onChangeEntries={setRoutineEntries}
            onChangeSpeed={setSpeedInput}
            onBlurSpeed={() => setSpeedInput(String(parsedSpeed))}
            locations={allowedLocations}
            edges={edges}
            startLocationId={currentLocationId}
            bypassBlockedLinks={bypassBlockedLinks}
            knownSecretLinks={knownSecretLinks}
            disabled={isLocked}
            allowEmpty={true}
            hideSpeedControl={true}
            hasSecretRedactedStops={hasSecretRoutine}
            onPickLocation={(initialLocId, onSelect) =>
              setPickerState({ kind: "routine", initialLocId, onSelect })
            }
          />
        ) : (
          <p className="muted" style={{ margin: "4px 0 0", fontSize: "0.75rem" }}>
            Daily clock routines are disabled on custom non-timestamp calendars. Use ordered Route stops below.
          </p>
        )}
      </section>

      {/* Section 2: Temporary / Looping Route */}
      <RouteStopsTable
        unitLabel={unitLabel}
        stops={routeStops}
        existingPlan={existingPlan}
        currentLocationId={currentLocationId}
        locations={allowedLocations}
        edges={edges}
        revealedEdgeIds={revealedEdgeIds}
        unlockLore={unlockLore}
        knownSecretLinks={knownSecretLinks}
        bypassBlockedLinks={bypassBlockedLinks}
        unitSpeedModifier={parsedSpeed}
        loop={loop}
        isLocked={isLocked}
        suggesting={suggestingLayer === "route"}
        hasRoutineFallback={routineEntries.length > 0 && clockParseable}
        onChangeStops={setRouteStops}
        onToggleLoop={setLoop}
        onClearRoute={() => {
          setRouteStops([]);
          setLoop(false);
        }}
        onPickMultiStops={() => setPickerState({ kind: "route_multi" })}
        onPickSingleStop={(stopIdx) => setPickerState({ kind: "route_single", stopIdx })}
        onSuggestRoute={onSuggest ? () => handleSuggestLayer("route") : undefined}
      />

      {/* Section 3: Collapsible Travel Settings */}
      <TravelSettingsPanel
        speedInput={speedInput}
        onChangeSpeed={setSpeedInput}
        onBlurSpeed={() => setSpeedInput(String(parsedSpeed))}
        edges={edges}
        locations={locations}
        allowedLocationIds={playerReachableIds}
        revealedEdgeIds={revealedEdgeIds}
        unlockLore={unlockLore}
        knownSecretLinks={knownSecretLinks}
        bypassBlockedLinks={bypassBlockedLinks}
        onToggleSecretLink={(edge) => handleToggleOverride(knownSecretLinks, setKnownSecretLinks, edge)}
        onToggleBlockedLink={(edge) => handleToggleOverride(bypassBlockedLinks, setBypassBlockedLinks, edge)}
        isLocked={isLocked}
      />

      {errorMsg && (
        <div role="alert" className="schedule-error-banner">
          {errorMsg}
        </div>
      )}

      {!draftMode && onSave && (
        <div className="schedule-save-bar">
          <div className="schedule-dirty-indicator">
            {isDirty ? "Unsaved changes" : existingPlan ? "Schedule saved" : "No saved schedule"}
          </div>
          <div className="schedule-save-actions">
            {(isDirty || onCancel) && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={saving}
                onClick={handleDiscard}
              >
                Discard
              </button>
            )}
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={isLocked || saving || !isDirty || hasValidationBlockers}
              onClick={() => {
                void handleSave();
              }}
            >
              {saving ? <Loader2 size={12} className="spin" /> : <Save size={12} />}
              <span>Save Schedule</span>
            </button>
          </div>
        </div>
      )}

      <MapLocationPickerModal
        isOpen={pickerState !== null}
        pickerMode={pickerState?.kind === "route_multi" ? "multi" : "single"}
        title={
          pickerState?.kind === "route_multi"
            ? `Pick Route Stops for ${unitLabel}`
            : `Select Destination for ${unitLabel}`
        }
        originLocationId={currentLocationId}
        playerLocationId={playerLocationId}
        initialSelectedLocationIds={
          pickerState?.kind === "route_multi"
            ? routeStops.map((s) => s.location_id).filter((id) => !isSecretRoutineLocationId(id))
            : pickerState?.kind === "route_single"
            ? [routeStops[pickerState.stopIdx]?.location_id ?? ""]
            : pickerState?.kind === "routine"
            ? [pickerState.initialLocId]
            : []
        }
        unitSpeedModifier={parsedSpeed}
        locations={locations}
        containers={containers}
        edges={edges}
        unlockLore={unlockLore}
        revealedEdgeIds={revealedEdgeIds}
        visitedLocationIds={visitedLocationIds}
        knownSecretLinks={knownSecretLinks}
        bypassBlockedLinks={bypassBlockedLinks}
        onCancel={() => setPickerState(null)}
        onConfirmSingle={(locId) => {
          if (pickerState?.kind === "routine") {
            pickerState.onSelect(locId);
          } else if (pickerState?.kind === "route_single") {
            setRouteStops((prev) =>
              prev.map((s, idx) => (idx === pickerState.stopIdx ? { ...s, location_id: locId } : s))
            );
          }
          setPickerState(null);
        }}
        onConfirmMulti={(locIds) => {
          setRouteStops((prev) =>
            locIds.map((id, idx) => {
              const matched = prev[idx]?.location_id === id ? prev[idx] : prev.find((p) => p.location_id === id);
              return {
                location_id: id,
                label: matched?.label ?? null,
                linger_minutes: matched?.linger_minutes ?? 30,
              };
            })
          );
          setPickerState(null);
        }}
      />
    </div>
  );
};
