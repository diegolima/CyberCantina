import type { MovementEvent, PartyRecord, TurnNodeRecord } from "../types";

export interface PovOffscreenDigest {
  id: string;
  startTurnId: string;
  endTurnId: string;
  startDepth: number;
  endDepth: number;
  turnCount: number;
  startTimestamp: string;
  endTimestamp: string;
  elapsedMinutes: number | null;
  locationsVisited: string[];
  movementHighlights: string[];
}

function summarizeOffscreenMovementEvent(
  ev: MovementEvent,
  viewerActorId: string,
  parties: readonly PartyRecord[],
  locNameMap: Readonly<Record<string, string>>
): string | null {
  const toName = locNameMap[ev.to_location_id] || ev.to_location_id;
  const fromName = locNameMap[ev.from_location_id] || ev.from_location_id;
  const isDirectTarget = ev.character_id === viewerActorId;
  const partyId = ev.party_id || ev.unit_id;
  const matchedParty =
    ev.unit_kind === "party"
      ? parties.find((p) => p.id === partyId && p.member_ids.includes(viewerActorId))
      : undefined;
  const isPartyTarget = Boolean(matchedParty);
  if (!isDirectTarget && !isPartyTarget) return null;

  const prefix =
    !isDirectTarget && isPartyTarget
      ? `${matchedParty?.name || ev.unit_name || "Party"}: `
      : "";

  let summary: string | null;
  switch (ev.kind) {
    case "route_departure":
    case "excused_departure":
      summary = `Departed ${fromName} toward ${toName}.`;
      break;
    case "moved":
    case "arrived_destination":
    case "arrived_at_player_location":
      summary = `Arrived at ${toName}.`;
      break;
    case "in_transit":
      summary = `Traveled between ${fromName} and ${toName}.`;
      break;
    case "knocked_at_threshold":
      summary = `Waited at the threshold of ${toName}.`;
      break;
    case "blocked":
      summary = `Route toward ${toName} was blocked.`;
      break;
    case "rerouted":
      summary = `Rerouted toward ${toName}.`;
      break;
    case "appointment_started":
    case "appointment_partial_started":
    case "appointment_completed":
    case "appointment_missed":
      summary = ev.note?.trim() || `${ev.kind.replace(/_/g, " ")} at ${toName}.`;
      break;
    default:
      summary = ev.note?.trim() || null;
  }
  return summary ? `${prefix}${summary}` : null;
}

/** Build a deterministic, spoiler-safe offscreen digest for a contiguous span of unwitnessed turns. */
export function buildOffscreenDigestForSpan(
  turns: readonly TurnNodeRecord[],
  viewerActorId: string,
  locNameMap: Readonly<Record<string, string>>
): PovOffscreenDigest {
  const first = turns[0];
  const last = turns[turns.length - 1];
  const startElapsed = first.world_snapshot?.campaign_elapsed_minutes;
  const endElapsed = last.world_snapshot?.campaign_elapsed_minutes;
  const elapsedMinutes =
    typeof startElapsed === "number" && typeof endElapsed === "number"
      ? Math.max(0, endElapsed - startElapsed)
      : null;

  const locationsVisited: string[] = [];
  const seenLocs = new Set<string>();
  const movementHighlights: string[] = [];
  const seenHighlights = new Set<string>();

  for (const t of turns) {
    const locId = t.character_states?.[viewerActorId]?.current_location_id;
    if (locId) {
      const locName = locNameMap[locId] || locId;
      if (!seenLocs.has(locName)) {
        seenLocs.add(locName);
        locationsVisited.push(locName);
      }
    }
    const turnParties = t.world_snapshot?.parties ?? [];
    for (const ev of t.post_turn?.party_event_delta?.movement_events ?? []) {
      const line = summarizeOffscreenMovementEvent(
        ev,
        viewerActorId,
        turnParties,
        locNameMap
      );
      if (line && !seenHighlights.has(line)) {
        seenHighlights.add(line);
        movementHighlights.push(line);
      }
    }
  }

  return {
    id: `offscreen:${first.id}:${last.id}`,
    startTurnId: first.id,
    endTurnId: last.id,
    startDepth: first.depth_index,
    endDepth: last.depth_index,
    turnCount: turns.length,
    startTimestamp: first.world_snapshot?.world_timestamp || "",
    endTimestamp: last.world_snapshot?.world_timestamp || "",
    elapsedMinutes,
    locationsVisited,
    movementHighlights,
  };
}
