import React from "react";
import type { AppointmentEntry, LocationNode } from "../../types";
import { AppointmentsSection } from "../party/AppointmentsSection";

export interface GmAppointmentsProposalSectionProps {
  unitLabel: string;
  appointments: AppointmentEntry[];
  worldTimestamp: string | null | undefined;
  clockParseable: boolean;
  locations: LocationNode[];
  isBusy: boolean;
  hasSecretRedacted: boolean;
  onChangeAppointments: (next: AppointmentEntry[]) => void;
}

/** Appointments editor block for GM Talk movement proposal cards (draft-mode when the clock is unknown). */
export const GmAppointmentsProposalSection: React.FC<GmAppointmentsProposalSectionProps> = ({
  unitLabel,
  appointments,
  worldTimestamp,
  clockParseable,
  locations,
  isBusy,
  hasSecretRedacted,
  onChangeAppointments,
}) => (
  <AppointmentsSection
    compact
    unitLabel={unitLabel}
    appointments={appointments}
    worldTimestamp={worldTimestamp ?? null}
    clockParseable={clockParseable}
    locations={locations}
    isLocked={isBusy}
    draftMode={worldTimestamp === undefined}
    hasSecretRedacted={hasSecretRedacted}
    onChangeAppointments={onChangeAppointments}
    onClearAppointments={() => onChangeAppointments([])}
  />
);
