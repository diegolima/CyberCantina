import React, { useMemo } from "react";
import { Lock, Users, X } from "lucide-react";
import type {
  AppointmentAttendee,
  CharacterRecord,
  PartyRecord,
} from "../../types";
import {
  appointmentAttendeeKey,
  buildAttendeeOptions,
  formatAppointmentAttendeeLabel,
} from "../../utils/appointmentAttendeeHelpers";

export interface AppointmentAttendeesPickerProps {
  attendees: readonly AppointmentAttendee[];
  unitKind?: "party" | "solo";
  unitId?: string;
  participants?: readonly CharacterRecord[];
  parties?: readonly PartyRecord[];
  personaName?: string | null;
  disabled?: boolean;
  hiddenInPlayerMode?: boolean;
  ariaLabel?: string;
  onChange: (next: AppointmentAttendee[]) => void;
}

/** Accessible chip-based attendee selector for appointments (Player, NPCs, NPC parties). */
export const AppointmentAttendeesPicker: React.FC<AppointmentAttendeesPickerProps> = ({
  attendees,
  unitKind = "solo",
  unitId = "",
  participants = [],
  parties = [],
  personaName = null,
  disabled = false,
  hiddenInPlayerMode = false,
  ariaLabel = "Meeting with attendees",
  onChange,
}) => {
  const options = useMemo(
    () =>
      buildAttendeeOptions({
        unitKind,
        unitId,
        participants,
        parties,
        personaName,
      }),
    [unitKind, unitId, participants, parties, personaName]
  );

  const lookups = useMemo(() => {
    const charNameById: Record<string, string> = {};
    for (const c of participants) charNameById[c.id] = c.name;
    const partyNameById: Record<string, string> = {};
    for (const p of parties) partyNameById[p.id] = p.name || "NPC Party";
    return { charNameById, partyNameById, personaName };
  }, [participants, parties, personaName]);

  if (hiddenInPlayerMode) {
    return (
      <div className="appointment-attendees-hidden-badge" title="Attendees belong to a secret venue hidden in Player Mode">
        <Lock size={11} aria-hidden="true" />
        <span>Attendees hidden in Player Mode</span>
      </div>
    );
  }

  const selectedKeys = new Set(attendees.map(appointmentAttendeeKey));
  const remaining = options.filter((o) => !selectedKeys.has(o.key));
  const playerOpts = remaining.filter((o) => o.groupLabel === "Player");
  const charOpts = remaining.filter((o) => o.groupLabel === "Characters");
  const partyOpts = remaining.filter((o) => o.groupLabel === "NPC Parties");

  const handleAddKey = (key: string) => {
    if (!key || disabled) return;
    const chosen = options.find((o) => o.key === key);
    if (!chosen || selectedKeys.has(chosen.key)) return;
    onChange([...attendees, { kind: chosen.kind, id: chosen.id }]);
  };

  const handleRemoveKey = (key: string) => {
    if (disabled) return;
    onChange(attendees.filter((a) => appointmentAttendeeKey(a) !== key));
  };

  return (
    <div className="appointment-attendees-row">
      <span className="appointment-attendees-label">
        <Users size={11} aria-hidden="true" />
        <span>Meeting with:</span>
      </span>

      <div className="appointment-attendees-chips" role="list" aria-label={ariaLabel}>
        {attendees.map((att) => {
          const key = appointmentAttendeeKey(att);
          const lbl = formatAppointmentAttendeeLabel(att, lookups);
          return (
            <span
              key={key}
              role="listitem"
              className={`appointment-attendee-chip appointment-attendee-chip--${att.kind}`}
            >
              <span>{lbl}</span>
              {!disabled && (
                <button
                  type="button"
                  className="appointment-attendee-remove"
                  aria-label={`Remove ${lbl}`}
                  title={`Remove ${lbl}`}
                  onClick={() => handleRemoveKey(key)}
                >
                  <X size={10} aria-hidden="true" />
                </button>
              )}
            </span>
          );
        })}

        {!disabled && remaining.length > 0 && (
          <select
            aria-label={`Add attendee for ${ariaLabel}`}
            className="field-select appointment-attendee-select"
            value=""
            onChange={(e) => {
              handleAddKey(e.target.value);
            }}
          >
            <option value="">
              {attendees.length === 0 ? "+ Solo (any attendee…)" : "+ Add attendee…"}
            </option>
            {playerOpts.length > 0 && (
              <optgroup label="Player">
                {playerOpts.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </optgroup>
            )}
            {charOpts.length > 0 && (
              <optgroup label="Characters">
                {charOpts.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </optgroup>
            )}
            {partyOpts.length > 0 && (
              <optgroup label="NPC Parties">
                {partyOpts.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        )}

        {disabled && attendees.length === 0 && (
          <span className="appointment-attendee-solo-muted">Solo</span>
        )}
      </div>
    </div>
  );
};
