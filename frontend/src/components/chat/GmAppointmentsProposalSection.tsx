import React from "react";
import type {
  AppointmentEntry,
  CharacterRecord,
  LocationNode,
  PartyRecord,
} from "../../types";
import { AppointmentsSection } from "../party/AppointmentsSection";

export interface GmAppointmentsProposalSectionProps {
  unitKind?: "party" | "solo";
  unitId?: string;
  unitLabel: string;
  appointments: AppointmentEntry[];
  worldTimestamp: string | null | undefined;
  clockParseable: boolean;
  locations: LocationNode[];
  participants?: readonly CharacterRecord[];
  parties?: readonly PartyRecord[];
  personaName?: string | null;
  mirrorToAttendees?: boolean;
  onToggleMirrorToAttendees?: (next: boolean) => void;
  isBusy: boolean;
  hasSecretRedacted: boolean;
  onChangeAppointments: (next: AppointmentEntry[]) => void;
}

/** Appointments editor block for GM Talk movement proposal cards (draft-mode when the clock is unknown). */
export const GmAppointmentsProposalSection: React.FC<GmAppointmentsProposalSectionProps> = ({
  unitKind,
  unitId,
  unitLabel,
  appointments,
  worldTimestamp,
  clockParseable,
  locations,
  participants,
  parties,
  personaName,
  mirrorToAttendees,
  onToggleMirrorToAttendees,
  isBusy,
  hasSecretRedacted,
  onChangeAppointments,
}) => (
  <AppointmentsSection
    compact
    unitKind={unitKind}
    unitId={unitId}
    unitLabel={unitLabel}
    appointments={appointments}
    worldTimestamp={worldTimestamp ?? null}
    clockParseable={clockParseable}
    locations={locations}
    participants={participants}
    parties={parties}
    personaName={personaName}
    mirrorToAttendees={mirrorToAttendees}
    onToggleMirrorToAttendees={onToggleMirrorToAttendees}
    isLocked={isBusy}
    draftMode={worldTimestamp === undefined}
    hasSecretRedacted={hasSecretRedacted}
    onChangeAppointments={onChangeAppointments}
    onClearAppointments={() => onChangeAppointments([])}
  />
);
