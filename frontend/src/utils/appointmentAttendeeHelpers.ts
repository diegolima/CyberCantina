import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  USER_PARTY_MEMBER_ID,
  type AppointmentAttendee,
  type AppointmentAttendeeKind,
  type AppointmentEntry,
  type CharacterRecord,
  type MovementPlan,
  type PartyRecord,
} from "../types";
import {
  filterOutControlledMemberIds,
  isControlledActorId,
  isControlledParty,
  type PovActorContext,
} from "./actorIdentity";
import { parseWorldTimestamp } from "./movementHelpers";

export const APPOINTMENT_EARLY_START_WINDOW_MINS = 15;

export interface AttendeeOption {
  kind: AppointmentAttendeeKind;
  id: string;
  key: string;
  label: string;
  groupLabel: "Player" | "Characters" | "NPC Parties";
}

export function appointmentAttendeeKey(att: Pick<AppointmentAttendee, "kind" | "id">): string {
  return att.kind === "player" ? "player" : `${att.kind}:${att.id}`;
}

export function isAppointmentOngoing(
  appt: Pick<AppointmentEntry, "status" | "end_requested_at"> | null | undefined
): boolean {
  return Boolean(
    appt && (appt.status === "ongoing" || appt.status === "ongoing_partial")
  );
}

export function hasLiveOngoingAppointment(
  plan: Pick<MovementPlan, "appointments"> | null | undefined
): boolean {
  return Boolean(
    plan?.appointments?.some(
      (a) =>
        (a.status === "ongoing" || a.status === "ongoing_partial") &&
        !a.end_requested_at
    )
  );
}

export function hasAnyNpcOrPartyAttendee(
  appointments: readonly AppointmentEntry[]
): boolean {
  return appointments.some((a) =>
    (a.meeting_with ?? []).some(
      (att) => att.kind === "character" || att.kind === "party"
    )
  );
}

export function buildAttendeeOptions(params: {
  unitKind?: "party" | "solo";
  unitId?: string;
  participants?: readonly CharacterRecord[];
  parties?: readonly PartyRecord[];
  personaName?: string | null;
  povContext?: PovActorContext;
}): AttendeeOption[] {
  const {
    unitKind = "solo",
    unitId = "",
    participants = [],
    parties = [],
    personaName,
    povContext,
  } = params;
  const options: AttendeeOption[] = [
    {
      kind: "player",
      id: USER_PARTY_MEMBER_ID,
      key: "player",
      label: personaName?.trim() || "Player",
      groupLabel: "Player",
    },
  ];
  const ownerParty =
    unitKind === "party" && unitId
      ? parties.find((p) => p.id === unitId)
      : undefined;
  const ownerExcl = new Set<string>(
    ownerParty
      ? filterOutControlledMemberIds(ownerParty.member_ids, povContext)
      : unitKind === "solo" && unitId
      ? [unitId]
      : []
  );

  for (const ch of participants) {
    if (ch.character_scope === "campaign_persona") continue;
    if (isControlledActorId(ch.id, povContext)) continue;
    if (ownerExcl.has(ch.id)) continue;
    options.push({
      kind: "character",
      id: ch.id,
      key: `character:${ch.id}`,
      label: ch.name,
      groupLabel: "Characters",
    });
  }
  for (const party of parties) {
    if (isControlledParty(party, povContext)) continue;
    if (unitKind === "party" && party.id === unitId) continue;
    options.push({
      kind: "party",
      id: party.id,
      key: `party:${party.id}`,
      label: party.name || "NPC Party",
      groupLabel: "NPC Parties",
    });
  }
  return options;
}

export function formatAppointmentAttendeeLabel(
  att: Pick<AppointmentAttendee, "kind" | "id">,
  lookups: {
    charNameById?: Readonly<Record<string, string>>;
    partyNameById?: Readonly<Record<string, string>>;
    personaName?: string | null;
    povContext?: PovActorContext;
  }
): string {
  if (att.kind === "player" || isControlledActorId(att.id, lookups.povContext)) {
    return (
      (att.kind === "character" ? lookups.charNameById?.[att.id] : undefined) ||
      lookups.personaName?.trim() ||
      "Player"
    );
  }
  if (att.kind === "party") {
    return lookups.partyNameById?.[att.id] || "NPC Party";
  }
  return lookups.charNameById?.[att.id] || att.id;
}

export function formatAppointmentAttendeesSummary(
  appt: Pick<AppointmentEntry, "meeting_with" | "meeting_with_hidden">,
  lookups: {
    charNameById?: Readonly<Record<string, string>>;
    partyNameById?: Readonly<Record<string, string>>;
    personaName?: string | null;
  }
): string | null {
  if (appt.meeting_with_hidden) {
    return "Attendees hidden in Player Mode";
  }
  const list = appt.meeting_with ?? [];
  if (list.length === 0) return null;
  return list.map((att) => formatAppointmentAttendeeLabel(att, lookups)).join(", ");
}

export function findOverlappingAppointmentIndexes(
  appointments: readonly AppointmentEntry[]
): Set<number> {
  const overlapping = new Set<number>();
  const windows: Array<{ idx: number; startMs: number; endMs: number }> = [];
  appointments.forEach((a, idx) => {
    if (a.end_requested_at || a.location_id === SECRET_ROUTINE_LOCATION_SENTINEL) return;
    const schedDt = parseWorldTimestamp(a.scheduled_arrival_at);
    if (!schedDt) return;
    const linger = Math.max(15, Math.min(1440, Math.round(a.linger_minutes ?? 30)));
    const startMs = schedDt.getTime() - APPOINTMENT_EARLY_START_WINDOW_MINS * 60 * 1000;
    const endMs = schedDt.getTime() + linger * 60 * 1000;
    windows.push({ idx, startMs, endMs });
  });
  windows.sort((x, y) => x.startMs - y.startMs);
  for (let i = 1; i < windows.length; i += 1) {
    if (windows[i].startMs < windows[i - 1].endMs) {
      overlapping.add(windows[i - 1].idx);
      overlapping.add(windows[i].idx);
    }
  }
  return overlapping;
}

export function sanitizeImportedAppointment(
  appt: AppointmentEntry,
  params: {
    targetUnitKind: "solo" | "party";
    targetUnitId: string;
    targetPartyMemberIds?: readonly string[];
    freshId: string;
    canonicalTimestamp: string;
  }
): AppointmentEntry {
  const { targetUnitKind, targetUnitId, targetPartyMemberIds = [], freshId, canonicalTimestamp } = params;
  const selfCharExcl = new Set<string>(
    targetUnitKind === "solo" && targetUnitId
      ? [targetUnitId]
      : filterOutControlledMemberIds(targetPartyMemberIds)
  );
  const linger = Math.max(15, Math.min(1440, Math.round(appt.linger_minutes ?? 30)));
  const grace = Math.max(
    15,
    Math.min(180, Math.min(linger, Math.round(appt.grace_minutes ?? 30)))
  );
  const seen = new Set<string>();
  const cleanMw: AppointmentAttendee[] = [];
  for (const att of appt.meeting_with ?? []) {
    if (att.kind === "character" && selfCharExcl.has(att.id)) continue;
    if (att.kind === "party" && targetUnitKind === "party" && att.id === targetUnitId) continue;
    const k = appointmentAttendeeKey(att);
    if (seen.has(k)) continue;
    seen.add(k);
    cleanMw.push(
      att.kind === "party" && att.fallback_member_ids?.length
        ? {
            kind: "party",
            id: att.id,
            fallback_member_ids: att.fallback_member_ids.filter((m) => !selfCharExcl.has(m)),
          }
        : { kind: att.kind, id: att.kind === "player" ? USER_PARTY_MEMBER_ID : att.id }
    );
  }
  return {
    id: freshId,
    scheduled_arrival_at: canonicalTimestamp,
    location_id: appt.location_id,
    label: appt.label?.trim() || null,
    linger_minutes: linger,
    grace_minutes: grace,
    meeting_with: cleanMw,
    status: "pending",
    group_id: null,
    arrived_at: null,
    started_at: null,
    attended_ids: [],
    separated_since_at: null,
    end_requested_at: null,
    end_request_reason: null,
    meeting_with_hidden: false,
  };
}
