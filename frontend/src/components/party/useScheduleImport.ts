import { useCallback, useMemo, useState } from "react";
import type {
  AppointmentEntry,
  RouteStop,
  RoutineEntry,
  ScheduleCopySource,
} from "../../types";
import {
  copyAppointmentsFromSource,
  copyRouteFromSource,
  copyRoutineFromSource,
  getEligibleAppointmentSources,
  getEligibleRouteSources,
  getEligibleRoutineSources,
  type EligibleAppointmentSource,
  type EligibleRouteSource,
  type EligibleRoutineSource,
} from "../../utils/scheduleImportHelpers";

export interface UseScheduleImportParams {
  copySources: readonly ScheduleCopySource[];
  unitKind: "solo" | "party";
  unitId: string;
  playerReachableIds: ReadonlySet<string> | undefined;
  locNameById: Readonly<Record<string, string>>;
  worldTimestamp: string | null;
  appointments: readonly AppointmentEntry[];
  routineCount: number;
  routeCount: number;
  isLocked: boolean;
  setAppointments: React.Dispatch<React.SetStateAction<AppointmentEntry[]>>;
  setRoutineEntries: React.Dispatch<React.SetStateAction<RoutineEntry[]>>;
  setRouteStops: React.Dispatch<React.SetStateAction<RouteStop[]>>;
  setLoop: React.Dispatch<React.SetStateAction<boolean>>;
  setDepartNextTurn: React.Dispatch<React.SetStateAction<boolean>>;
  setErrorMsg: React.Dispatch<React.SetStateAction<string | null>>;
}

export function useScheduleImport({
  copySources,
  unitKind,
  unitId,
  playerReachableIds,
  locNameById,
  worldTimestamp,
  appointments,
  routineCount,
  routeCount,
  isLocked,
  setAppointments,
  setRoutineEntries,
  setRouteStops,
  setLoop,
  setDepartNextTurn,
  setErrorMsg,
}: UseScheduleImportParams) {
  const [importNotice, setImportNotice] = useState<string | null>(null);

  const eligibleAppointments = useMemo(
    () =>
      getEligibleAppointmentSources({
        sources: copySources,
        excludeUnitKind: unitKind,
        excludeUnitId: unitId,
        allowedLocationIds: playerReachableIds,
        locNameById,
        worldTimestamp,
        existingAppointments: appointments,
      }),
    [copySources, unitKind, unitId, playerReachableIds, locNameById, worldTimestamp, appointments]
  );

  const eligibleRoutineSources = useMemo(
    () =>
      getEligibleRoutineSources({
        sources: copySources,
        excludeUnitKind: unitKind,
        excludeUnitId: unitId,
        allowedLocationIds: playerReachableIds,
      }),
    [copySources, unitKind, unitId, playerReachableIds]
  );

  const eligibleRouteSources = useMemo(
    () =>
      getEligibleRouteSources({
        sources: copySources,
        excludeUnitKind: unitKind,
        excludeUnitId: unitId,
        allowedLocationIds: playerReachableIds,
        locNameById,
      }),
    [copySources, unitKind, unitId, playerReachableIds, locNameById]
  );

  const handleImportAppointment = useCallback(
    (source: EligibleAppointmentSource, appointmentId?: string) => {
      if (isLocked) return;
      const result = copyAppointmentsFromSource({
        source,
        existingAppointments: appointments,
        appointmentId,
        targetUnitKind: unitKind,
        targetUnitId: unitId,
      });
      if (result.addedCount > 0) {
        setAppointments(result.appointments);
      }
      setImportNotice(result.notice);
      setErrorMsg(null);
    },
    [isLocked, appointments, unitKind, unitId, setAppointments, setErrorMsg]
  );

  const handleImportRoutine = useCallback(
    (source: EligibleRoutineSource) => {
      if (isLocked || routineCount > 0) return;
      const result = copyRoutineFromSource(source);
      if (result.entries.length > 0) {
        setRoutineEntries(result.entries);
      }
      setImportNotice(result.notice);
      setErrorMsg(null);
    },
    [isLocked, routineCount, setRoutineEntries, setErrorMsg]
  );

  const handleImportRoute = useCallback(
    (source: EligibleRouteSource) => {
      if (isLocked || routeCount > 0) return;
      const result = copyRouteFromSource(source);
      if (result.stops.length > 0) {
        setRouteStops(result.stops);
        setLoop(result.loop);
        setDepartNextTurn(false);
      }
      setImportNotice(result.notice);
      setErrorMsg(null);
    },
    [isLocked, routeCount, setRouteStops, setLoop, setDepartNextTurn, setErrorMsg]
  );

  return {
    importNotice,
    setImportNotice,
    eligibleAppointments,
    eligibleRoutineSources,
    eligibleRouteSources,
    handleImportAppointment,
    handleImportRoutine,
    handleImportRoute,
  };
}
