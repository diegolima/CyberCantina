import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Save, Sparkles, X } from "lucide-react";
import type {
  AppointmentEntry,
  CharacterRecord,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
  MovementPlan,
  MovementPlanMode,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  PartyRecord,
  RouteStop,
  RoutineEntry,
  ScheduleCopySource,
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
} from "../../utils/movementHelpers";
import {
  findRoutineScheduleOverlaps,
  getRouteStopsFromPlan,
  isRouteDepartureEligible,
  sortRoutineEntriesWithDays,
  toggleMovementLinkOverride,
} from "../../utils/scheduleHelpers";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import {
  resolveUnitTraversableEdges,
  type AccessCapableItem,
} from "../../utils/spatialAccessHelpers";
import { AppointmentsSection } from "./AppointmentsSection";
import { RouteStopsTable } from "./RouteStopsTable";
import { ScheduleRoutineSection } from "./ScheduleRoutineSection";
import { ScheduleStatusStrip } from "./ScheduleStatusStrip";
import { TravelSettingsPanel } from "./TravelSettingsPanel";
import { useScheduleImport } from "./useScheduleImport";

const EMPTY_CONTAINERS: LocationContainer[] = [];
const EMPTY_IDS: string[] = [];
const EMPTY_COPY_SOURCES: ScheduleCopySource[] = [];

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
  isPausedInParty?: boolean;
  warningBanner?: React.ReactNode;
  copySources?: ScheduleCopySource[];
  participants?: readonly CharacterRecord[];
  parties?: readonly PartyRecord[];
  personaName?: string | null;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitKeyItems?: readonly AccessCapableItem[];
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
  | { kind: "appointment"; initialLocId: string; onSelect: (locId: string) => void }
  | { kind: "routine"; initialLocId: string; onSelect: (locId: string) => void }
  | { kind: "route_single"; stopIdx: number }
  | { kind: "route_multi" }
  | null;

export const ScheduleEditor: React.FC<ScheduleEditorProps> = ({
  unitKind,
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
  isPausedInParty = false,
  warningBanner,
  copySources = EMPTY_COPY_SOURCES,
  participants,
  parties,
  personaName,
  edgeBlockOverrides = null,
  unitKeyItems = [],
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
  const effectiveTraversalEdges = useMemo(
    () =>
      resolveUnitTraversableEdges({
        edges,
        edgeBlockOverrides,
        unitItems: unitKeyItems,
      }),
    [edges, edgeBlockOverrides, unitKeyItems]
  );

  const hydrateState = (plan: MovementPlan | null | undefined) => ({
    appointments: sortAppointments(plan?.appointments ?? []),
    routine: sortRoutineEntriesWithDays(plan?.routine_entries ?? []),
    route: getRouteStopsFromPlan(plan),
    loop: Boolean(plan?.loop),
    departNextTurn: Boolean(plan?.depart_next_turn),
    speed: String(plan?.unit_speed_modifier ?? 1.0),
    secret: [...(plan?.known_secret_links ?? [])],
    blocked: [...(plan?.bypass_blocked_links ?? [])],
  });

  const [appointments, setAppointments] = useState<AppointmentEntry[]>(
    () => hydrateState(existingPlan).appointments
  );
  const [routineEntries, setRoutineEntries] = useState<RoutineEntry[]>(
    () => hydrateState(existingPlan).routine
  );
  const [routeStops, setRouteStops] = useState<RouteStop[]>(
    () => hydrateState(existingPlan).route
  );
  const [loop, setLoop] = useState<boolean>(() => Boolean(existingPlan?.loop));
  const [departNextTurn, setDepartNextTurn] = useState<boolean>(
    () => Boolean(existingPlan?.depart_next_turn)
  );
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
  const [mirrorToAttendees, setMirrorToAttendees] = useState(true);
  const [endingAppointmentId, setEndingAppointmentId] = useState<string | null>(null);
  const [suggestingLayer, setSuggestingLayer] = useState<"routine" | "route" | null>(null);
  const [suggestRationale, setSuggestRationale] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [pickerState, setPickerState] = useState<ActivePickerState>(null);

  const playerReachableIds = useMemo(() => {
    if (unlockLore) return undefined;
    return computeNonSecretReachableLocationIds(locations, edges, {
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: playerLocationId,
    });
  }, [unlockLore, locations, edges, playerLocationId, revealedEdgeIds, visitedLocationIds]);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of locations) map[l.id] = l.name;
    return map;
  }, [locations]);

  const {
    importNotice,
    setImportNotice,
    eligibleAppointments,
    eligibleRoutineSources,
    eligibleRouteSources,
    handleImportAppointment,
    handleImportRoutine,
    handleImportRoute,
  } = useScheduleImport({
    copySources,
    unitKind,
    unitId,
    playerReachableIds,
    locNameById,
    worldTimestamp,
    appointments,
    routineCount: routineEntries.length,
    routeCount: routeStops.length,
    isLocked,
    setAppointments,
    setRoutineEntries,
    setRouteStops,
    setLoop,
    setDepartNextTurn,
    setErrorMsg,
  });

  const prevIdentityRef = useRef<string>("");
  const serializedPlan = useMemo(() => JSON.stringify(existingPlan ?? null), [existingPlan]);
  const currentIdentity = `${unitId}::${serializedPlan}`;

  useEffect(() => {
    if (prevIdentityRef.current === currentIdentity) return;
    prevIdentityRef.current = currentIdentity;
    const h = hydrateState(existingPlan);
    setAppointments(h.appointments);
    setRoutineEntries(h.routine);
    setRouteStops(h.route);
    setLoop(h.loop);
    setDepartNextTurn(h.departNextTurn);
    setSpeedInput(h.speed);
    setKnownSecretLinks(h.secret);
    setBypassBlockedLinks(h.blocked);
    setSuggestRationale(null);
    setImportNotice(null);
    setErrorMsg(null);
  }, [currentIdentity, existingPlan, setImportNotice]);

  const allowedLocations = useMemo(() => {
    if (!playerReachableIds) return locations;
    return locations.filter((l) => playerReachableIds.has(l.id));
  }, [locations, playerReachableIds]);

  const currentLoc = useMemo(
    () => locations.find((l) => l.id === currentLocationId) ?? null,
    [locations, currentLocationId]
  );

  const parsedSpeed = useMemo(() => {
    const num = Number(speedInput);
    if (!Number.isFinite(num)) return 1.0;
    return Math.round(Math.max(0.25, Math.min(10, num)) * 100) / 100;
  }, [speedInput]);

  const routeDepartureEligible = useMemo(
    () =>
      isRouteDepartureEligible({
        draftMode,
        isPausedInParty,
        existingPlan,
        currentLocationId,
        playerLocationId,
        routeStops,
        edges,
        unlockLore,
        revealedEdgeIds,
        knownSecretLinks,
        bypassBlockedLinks,
        unitSpeedModifier: parsedSpeed,
      }),
    [
      draftMode,
      isPausedInParty,
      existingPlan,
      currentLocationId,
      playerLocationId,
      routeStops,
      edges,
      unlockLore,
      revealedEdgeIds,
      knownSecretLinks,
      bypassBlockedLinks,
      parsedSpeed,
    ]
  );

  useEffect(() => {
    if (!routeDepartureEligible && departNextTurn) {
      setDepartNextTurn(false);
    }
  }, [routeDepartureEligible, departNextTurn]);

  const isDirty = useMemo(() => {
    if (draftMode) return false;
    const baseline = hydrateState(existingPlan);
    const snapCurrent = JSON.stringify({
      appointments,
      routine: routineEntries,
      route: routeStops,
      loop,
      departNextTurn: routeDepartureEligible ? departNextTurn : false,
      speed: parsedSpeed,
      secret: knownSecretLinks,
      blocked: bypassBlockedLinks,
    });
    const snapBaseline = JSON.stringify({
      appointments: baseline.appointments,
      routine: baseline.routine,
      route: baseline.route,
      loop: baseline.loop,
      departNextTurn: baseline.departNextTurn,
      speed: Number(baseline.speed) || 1.0,
      secret: baseline.secret,
      blocked: baseline.blocked,
    });
    return snapCurrent !== snapBaseline;
  }, [
    draftMode,
    existingPlan,
    appointments,
    routineEntries,
    routeStops,
    loop,
    routeDepartureEligible,
    departNextTurn,
    parsedSpeed,
    knownSecretLinks,
    bypassBlockedLinks,
  ]);

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  const buildValidatedPayload = useCallback((): MovementPlanUpdatePayload | null => {
    const visibleAppts = appointments
      .filter((a) => !isSecretRoutineLocationId(a.location_id))
      .map((a) => ({ ...a, label: a.label?.trim() || null }));
    const visibleRoutine = routineEntries
      .filter((e) => !isSecretRoutineLocationId(e.location_id))
      .map((e) => ({ ...e, label: e.label?.trim() || null }));
    const visibleStops = routeStops
      .filter((s) => !isSecretRoutineLocationId(s.location_id))
      .map((s) => ({ ...s, label: s.label?.trim() || null }));
    if (visibleAppts.length === 0 && visibleRoutine.length === 0 && visibleStops.length === 0) {
      return null;
    }
    const cleanTargetIds = visibleStops.map((s) => s.location_id);
    const effLoop = Boolean(loop && new Set(cleanTargetIds).size >= 2);
    return {
      mode: visibleStops.length > 0 ? "manual" : "routine",
      route_stops: visibleStops,
      target_location_ids: cleanTargetIds,
      routine_entries: visibleRoutine.length > 0 ? sortRoutineEntriesWithDays(visibleRoutine) : [],
      appointments: visibleAppts.length > 0 ? sortAppointments(visibleAppts) : [],
      loop: effLoop,
      dwell_minutes: visibleStops[0]?.linger_minutes ?? 0,
      unit_speed_modifier: parsedSpeed,
      known_secret_links: unlockLore ? knownSecretLinks : [],
      bypass_blocked_links: bypassBlockedLinks,
      depart_next_turn: Boolean(visibleStops.length > 0 && routeDepartureEligible && departNextTurn),
      mirror_to_attendees: mirrorToAttendees,
    };
  }, [
    appointments, routineEntries, routeStops, loop, parsedSpeed,
    unlockLore, knownSecretLinks, bypassBlockedLinks, routeDepartureEligible, departNextTurn, mirrorToAttendees,
  ]);

  useEffect(() => {
    if (!draftMode || !onDraftChange) return;
    if (
      hasInvalidRoutineTimes(routineEntries) ||
      findRoutineScheduleOverlaps(routineEntries).size > 0 ||
      Boolean(getAppointmentValidationError(appointments, worldTimestamp, true))
    ) {
      onDraftChange(null);
      return;
    }
    onDraftChange(buildValidatedPayload());
  }, [draftMode, onDraftChange, appointments, routineEntries, worldTimestamp, buildValidatedPayload]);

  const handleDiscard = () => {
    const h = hydrateState(existingPlan);
    setAppointments(h.appointments);
    setRoutineEntries(h.routine);
    setRouteStops(h.route);
    setLoop(h.loop);
    setDepartNextTurn(h.departNextTurn);
    setSpeedInput(h.speed);
    setKnownSecretLinks(h.secret);
    setBypassBlockedLinks(h.blocked);
    setImportNotice(null);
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
    const apptErr = getAppointmentValidationError(appointments, worldTimestamp, draftMode);
    if (apptErr) {
      setErrorMsg(apptErr);
      return { ok: false, error: apptErr };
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
    const visibleAppts = appointments.filter((a) => !isSecretRoutineLocationId(a.location_id));
    const visibleStops = routeStops.filter((s) => !isSecretRoutineLocationId(s.location_id));
    const visibleRoutine = routineEntries.filter((e) => !isSecretRoutineLocationId(e.location_id));
    const hasSecretOnly =
      appointments.some((a) => isSecretRoutineLocationId(a.location_id)) ||
      routineEntries.some((e) => isSecretRoutineLocationId(e.location_id)) ||
      routeStops.some((s) => isSecretRoutineLocationId(s.location_id));
    const hasSecretInExisting =
      !unlockLore &&
      (hasSecretOnly ||
        (existingPlan?.appointments ?? []).some((a) => isSecretRoutineLocationId(a.location_id)) ||
        (existingPlan?.routine_entries ?? []).some((e) => isSecretRoutineLocationId(e.location_id)) ||
        getRouteStopsFromPlan(existingPlan).some((s) => isSecretRoutineLocationId(s.location_id)));

    const hadRoute = getRouteStopsFromPlan(existingPlan).length > 0;
    const hadRoutine = (existingPlan?.routine_entries?.length ?? 0) > 0;
    const hadAppts = (existingPlan?.appointments?.length ?? 0) > 0;

    if (visibleStops.length === 0 && visibleRoutine.length === 0 && visibleAppts.length === 0) {
      if (!existingPlan) {
        const msg = "Add at least one Appointment, Routine, or Route stop before saving.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      }
      setSaving(true);
      setErrorMsg(null);
      try {
        await onSave(
          hasSecretInExisting
            ? {
                clear_route: hadRoute && visibleStops.length === 0,
                clear_routine: hadRoutine && visibleRoutine.length === 0,
                clear_appointments: hadAppts && visibleAppts.length === 0,
              }
            : { clear: true }
        );
        return { ok: true };
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to clear schedule.";
        setErrorMsg(msg);
        return { ok: false, error: msg };
      } finally {
        setSaving(false);
      }
    }

    const payload = buildValidatedPayload();
    if (!payload) {
      const msg = "Add at least one Appointment, Routine, or Route stop before saving.";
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
        clear_appointments: visibleAppts.length === 0 && hadAppts,
      });
      setAppointments((prev) => [
        ...(payload.appointments ?? []),
        ...(!unlockLore ? prev.filter((a) => isSecretRoutineLocationId(a.location_id)) : []),
      ]);
      setRoutineEntries(payload.routine_entries ?? []);
      setRouteStops(payload.route_stops ?? []);
      setImportNotice(null);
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
    setImportNotice(null);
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

  const handleEndAppointmentNow = async (appointmentId: string) => {
    if (!onSave || isLocked) return;
    setEndingAppointmentId(appointmentId);
    setErrorMsg(null);
    try {
      await onSave({ end_appointment_id: appointmentId });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to end appointment.");
    } finally {
      setEndingAppointmentId(null);
    }
  };

  const hasSecretAppointments = appointments.some((a) => isSecretRoutineLocationId(a.location_id));
  const hasSecretRoutine = routineEntries.some((e) => isSecretRoutineLocationId(e.location_id));

  const hasValidationBlockers =
    Boolean(getAppointmentValidationError(appointments, worldTimestamp, draftMode)) ||
    (routineEntries.length > 0 &&
      (hasInvalidRoutineTimes(routineEntries) || findRoutineScheduleOverlaps(routineEntries).size > 0));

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

      {importNotice && (
        <div role="status" className="schedule-import-notice">
          <span>{importNotice}</span>
          <button
            type="button"
            className="schedule-import-notice-close"
            aria-label="Dismiss import notice"
            onClick={() => setImportNotice(null)}
          >
            <X size={12} />
          </button>
        </div>
      )}

      {/* Section 0: One-Time Dated Appointments */}
      <AppointmentsSection
        unitKind={unitKind}
        unitId={unitId}
        unitLabel={unitLabel}
        appointments={appointments}
        activeAppointmentId={existingPlan?.active_appointment_id}
        worldTimestamp={worldTimestamp}
        clockParseable={clockParseable}
        locations={allowedLocations}
        participants={participants}
        parties={parties}
        personaName={personaName}
        mirrorToAttendees={mirrorToAttendees}
        isLocked={isLocked}
        draftMode={draftMode}
        hasSecretRedacted={hasSecretAppointments}
        endingAppointmentId={endingAppointmentId}
        importSources={eligibleAppointments.sources}
        totalImportableCount={eligibleAppointments.totalImportableCount}
        onImportAppointment={handleImportAppointment}
        onChangeAppointments={setAppointments}
        onToggleMirrorToAttendees={setMirrorToAttendees}
        onEndAppointmentNow={draftMode || !onSave ? undefined : handleEndAppointmentNow}
        onClearAppointments={() => setAppointments((prev) => (unlockLore ? [] : prev.filter((a) => isSecretRoutineLocationId(a.location_id))))}
        onPickLocation={(initialLocId, onSelect) => setPickerState({ kind: "appointment", initialLocId, onSelect })}
      />

      {/* Section 1: Daily / Recurring Routine */}
      <ScheduleRoutineSection
        unitKey={unitId}
        unitLabel={unitLabel}
        entries={routineEntries}
        speedInput={speedInput}
        clockParseable={clockParseable}
        locations={allowedLocations}
        edges={effectiveTraversalEdges}
        currentLocationId={currentLocationId}
        bypassBlockedLinks={bypassBlockedLinks}
        knownSecretLinks={knownSecretLinks}
        edgeBlockOverrides={edgeBlockOverrides}
        unitKeyItems={unitKeyItems}
        isLocked={isLocked}
        suggesting={suggestingLayer === "routine"}
        hasSecretRedactedStops={hasSecretRoutine}
        importSources={eligibleRoutineSources}
        onChangeEntries={setRoutineEntries}
        onChangeSpeed={setSpeedInput}
        onBlurSpeed={() => setSpeedInput(String(parsedSpeed))}
        onPickLocation={(initialLocId, onSelect) => setPickerState({ kind: "routine", initialLocId, onSelect })}
        onSuggestRoutine={onSuggest ? () => handleSuggestLayer("routine") : undefined}
        onImportRoutine={handleImportRoutine}
      />

      {/* Section 2: Temporary / Looping Route */}
      <RouteStopsTable
        unitLabel={unitLabel}
        stops={routeStops}
        existingPlan={existingPlan}
        currentLocationId={currentLocationId}
        locations={allowedLocations}
        edges={effectiveTraversalEdges}
        revealedEdgeIds={revealedEdgeIds}
        unlockLore={unlockLore}
        knownSecretLinks={knownSecretLinks}
        bypassBlockedLinks={bypassBlockedLinks}
        unitSpeedModifier={parsedSpeed}
        loop={loop}
        showDepartNextTurn={!draftMode && routeDepartureEligible}
        departNextTurn={departNextTurn}
        isLocked={isLocked}
        suggesting={suggestingLayer === "route"}
        hasRoutineFallback={routineEntries.length > 0 && clockParseable}
        importSources={eligibleRouteSources}
        onImportRoute={handleImportRoute}
        onChangeStops={setRouteStops}
        onToggleLoop={setLoop}
        onToggleDepartNextTurn={setDepartNextTurn}
        onClearRoute={() => { setRouteStops([]); setLoop(false); setDepartNextTurn(false); }}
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
        edgeBlockOverrides={edgeBlockOverrides}
        unitKeyItems={unitKeyItems}
        unlockLore={unlockLore}
        knownSecretLinks={knownSecretLinks}
        bypassBlockedLinks={bypassBlockedLinks}
        onToggleSecretLink={(edge) => setKnownSecretLinks((prev) => toggleMovementLinkOverride(prev, edge))}
        onToggleBlockedLink={(edge) => setBypassBlockedLinks((prev) => toggleMovementLinkOverride(prev, edge))}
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
              <button type="button" className="btn btn-secondary btn-sm" disabled={saving} onClick={handleDiscard}>
                Discard
              </button>
            )}
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={isLocked || saving || !isDirty || hasValidationBlockers}
              onClick={() => void handleSave()}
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
            : pickerState?.kind === "routine" || pickerState?.kind === "appointment"
            ? [pickerState.initialLocId]
            : []
        }
        unitSpeedModifier={parsedSpeed}
        locations={locations} containers={containers} edges={effectiveTraversalEdges}
        unlockLore={unlockLore} revealedEdgeIds={revealedEdgeIds} visitedLocationIds={visitedLocationIds}
        knownSecretLinks={knownSecretLinks} bypassBlockedLinks={bypassBlockedLinks}
        edgeBlockOverrides={edgeBlockOverrides} unitKeyItems={unitKeyItems}
        onCancel={() => setPickerState(null)}
        onConfirmSingle={(locId) => {
          if (pickerState?.kind === "routine" || pickerState?.kind === "appointment") {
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
