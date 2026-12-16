import {
  type AppointmentEntry,
  type AppointmentStatus,
  type CharacterRecord,
  type MovementPlan,
  type PartyRecord,
} from "../types";
import {
  isAppointmentAttendeeControlled,
  isControlledParty,
  type PovActorContext,
} from "./actorIdentity";

const ACTIVE_APPOINTMENT_STATUSES: ReadonlySet<AppointmentStatus> = new Set([
  "pending",
  "ongoing_partial",
  "ongoing",
]);

export function isBundledCharacter(
  char: Pick<CharacterRecord, "character_scope"> | null | undefined
): boolean {
  return char?.character_scope === "world_bundled";
}

function isActivePlayerAppointment(
  appt: AppointmentEntry,
  povContext?: PovActorContext
): boolean {
  if (appt.status && !ACTIVE_APPOINTMENT_STATUSES.has(appt.status)) {
    return false;
  }
  if (!appt.meeting_with || appt.meeting_with.length === 0) {
    return true;
  }
  return appt.meeting_with.some((att) =>
    isAppointmentAttendeeControlled(att, povContext)
  );
}

function hasActivePlayerAppointment(
  plan: MovementPlan | null | undefined,
  povContext?: PovActorContext
): boolean {
  if (!plan?.appointments?.length) return false;
  return plan.appointments.some((appt) => isActivePlayerAppointment(appt, povContext));
}

/**
 * A world-bundled local is promoted to full companion/map visibility whenever
 * they are in the player's active party or participate in an active player-facing appointment.
 */
export function isBundledCharacterPromoted(params: {
  characterId: string;
  activeParties?: readonly PartyRecord[];
  movementPlan?: MovementPlan | null;
  povContext?: PovActorContext;
}): boolean {
  const { characterId, activeParties = [], movementPlan = null, povContext } = params;
  if (!characterId) return false;

  for (const party of activeParties) {
    const isControlled = isControlledParty(party, povContext);
    if (isControlled && party.member_ids.includes(characterId)) {
      return true;
    }
    const partyContainsChar = party.member_ids.includes(characterId);
    if (party.movement_plan?.appointments?.length) {
      for (const appt of party.movement_plan.appointments) {
        if (appt.status && !ACTIVE_APPOINTMENT_STATUSES.has(appt.status)) {
          continue;
        }
        if (partyContainsChar && isActivePlayerAppointment(appt, povContext)) {
          return true;
        }
        if (
          isControlled &&
          appt.meeting_with?.some(
            (att) => att.kind === "character" && att.id === characterId
          )
        ) {
          return true;
        }
      }
    }
  }

  return hasActivePlayerAppointment(movementPlan, povContext);
}

export function isBundledCharacterVisibleOnMapOrElsewhere(params: {
  char: Pick<CharacterRecord, "id" | "character_scope">;
  unlockLore: boolean;
  activeParties?: readonly PartyRecord[];
  movementPlan?: MovementPlan | null;
  povContext?: PovActorContext;
}): boolean {
  if (!isBundledCharacter(params.char)) return true;
  if (params.unlockLore) return true;
  return isBundledCharacterPromoted({
    characterId: params.char.id,
    activeParties: params.activeParties,
    movementPlan: params.movementPlan,
    povContext: params.povContext,
  });
}

export function isBundledCharacterVisibleInCodex(params: {
  char: Pick<CharacterRecord, "id" | "character_scope">;
  unlockLore: boolean;
  metCharacterIds?: ReadonlySet<string> | readonly string[];
  activeParties?: readonly PartyRecord[];
  movementPlan?: MovementPlan | null;
  povContext?: PovActorContext;
}): boolean {
  if (!isBundledCharacter(params.char)) return true;
  if (params.unlockLore) return true;
  const met = params.metCharacterIds;
  if (met) {
    const isMet = Array.isArray(met)
      ? met.includes(params.char.id)
      : (met as ReadonlySet<string>).has(params.char.id);
    if (isMet) return true;
  }
  return isBundledCharacterPromoted({
    characterId: params.char.id,
    activeParties: params.activeParties,
    movementPlan: params.movementPlan,
    povContext: params.povContext,
  });
}

export function isBundledCharacterEligibleForRemoteMention(params: {
  char: Pick<CharacterRecord, "id" | "character_scope">;
  isColocated: boolean;
  unlockLore: boolean;
  metCharacterIds?: ReadonlySet<string> | readonly string[];
  activeParties?: readonly PartyRecord[];
  movementPlan?: MovementPlan | null;
  povContext?: PovActorContext;
}): boolean {
  if (!isBundledCharacter(params.char)) return true;
  if (params.isColocated) return true;
  return isBundledCharacterVisibleInCodex({
    char: params.char,
    unlockLore: params.unlockLore,
    metCharacterIds: params.metCharacterIds,
    activeParties: params.activeParties,
    movementPlan: params.movementPlan,
    povContext: params.povContext,
  });
}
