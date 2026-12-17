import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  CampaignTurnSendOptions,
  DiceMode,
  NeighborLocationView,
  TurnNodeRecord,
  TurnTreeNodeSummary,
} from "../types";
import {
  isControlledParty,
  resolveActivePovActorId,
  resolveActorBypassBlockedLinks,
} from "./actorIdentity";
import { formatQuickExitMessage } from "./partyHelpers";
import { resolvePlayerMapEdgeAccess } from "./spatialAccessHelpers";

export const FAST_MOVE_EXITS_STORAGE_KEY = "cybercantina.fastMoveExits";

export function isFastTravelTurn(
  turn: Pick<TurnNodeRecord | TurnTreeNodeSummary, "actor_id">
): boolean {
  return turn.actor_id === "__fast_travel__";
}

export function isSyntheticWaypointTurn(
  turn: Pick<TurnNodeRecord | TurnTreeNodeSummary, "actor_id">
): boolean {
  return turn.actor_id === "__arrival__" || turn.actor_id === "__fast_travel__";
}

export function resolveWaypointNodeDescription(
  turn: Pick<TurnNodeRecord | TurnTreeNodeSummary, "actor_id">,
  locationName: string
): string {
  if (isFastTravelTurn(turn)) {
    return locationName ? `Fast Move: ${locationName}` : "Fast Move";
  }
  return locationName ? `Arrived: ${locationName}` : "Map Move";
}

export function loadFastMoveExitsPreference(): boolean {
  try {
    if (typeof window === "undefined" || !window.localStorage) return true;
    const raw = window.localStorage.getItem(FAST_MOVE_EXITS_STORAGE_KEY);
    if (raw === "false" || raw === "0") return false;
    return true;
  } catch {
    return true;
  }
}

const fastMovePreferenceListeners = new Set<(enabled: boolean) => void>();

/** Subscribe to Fast Move Exits toggle updates across sibling panes and tabs. */
export function subscribeFastMoveExitsPreference(
  listener: (enabled: boolean) => void
): () => void {
  fastMovePreferenceListeners.add(listener);
  if (typeof window === "undefined") {
    return () => {
      fastMovePreferenceListeners.delete(listener);
    };
  }
  const handleStorage = (e: StorageEvent) => {
    if (e.key === FAST_MOVE_EXITS_STORAGE_KEY) {
      listener(loadFastMoveExitsPreference());
    }
  };
  window.addEventListener("storage", handleStorage);
  return () => {
    fastMovePreferenceListeners.delete(listener);
    window.removeEventListener("storage", handleStorage);
  };
}

export function saveFastMoveExitsPreference(enabled: boolean): void {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      window.localStorage.setItem(FAST_MOVE_EXITS_STORAGE_KEY, enabled ? "true" : "false");
    }
  } catch {
    // Ignore storage failures in private browsing or restricted contexts
  }
  for (const listener of fastMovePreferenceListeners) {
    listener(enabled);
  }
}

/** Build a canonical quick-exit turn payload shared by Composer Exits and Map Move buttons. */
export function buildQuickExitTurnPayload(params: {
  nb: NeighborLocationView;
  hasCoLocatedParty: boolean;
  canFastTravel: boolean;
  diceMode?: DiceMode;
  manualDiceOverride?: number | null;
  towardDestinationName?: string | null;
}): CampaignTurnSendOptions {
  const {
    nb,
    hasCoLocatedParty,
    canFastTravel,
    diceMode = "disabled",
    manualDiceOverride = null,
    towardDestinationName = null,
  } = params;
  const resolvedDiceMode: DiceMode =
    diceMode === "forced"
      ? "forced"
      : nb.is_blocked || (nb.obstacles?.length ?? 0) > 0
        ? "auto"
        : "disabled";
  return {
    userMessage: formatQuickExitMessage(nb, hasCoLocatedParty, towardDestinationName),
    diceMode: resolvedDiceMode,
    manualDiceOverride:
      diceMode === "forced" && manualDiceOverride !== null && !Number.isNaN(manualDiceOverride)
        ? manualDiceOverride
        : null,
    ...(canFastTravel ? { fastTravelEdgeId: nb.edge_id } : {}),
  };
}

/** Build a canonical multi-hop fast-travel turn payload shared by Composer and Full Map. */
export function buildTravelToTurnPayload(params: {
  targetLocationId: string;
  destinationName: string;
  hasCoLocatedParty: boolean;
}): CampaignTurnSendOptions {
  const prefix = params.hasCoLocatedParty ? "We" : "I";
  return {
    userMessage: `${prefix} head toward ${params.destinationName}.`,
    fastTravelTargetLocationId: params.targetLocationId,
    diceMode: "disabled",
  };
}

export function isOriginClearForFastTravelCue(
  bundle: CampaignStateBundle | null | undefined,
  coLocatedPartyNpcIds: readonly string[]
): boolean {
  if (!bundle) return false;
  const activeLocId = bundle.active_location?.id;
  if (!activeLocId) return false;

  const companionSet = new Set(coLocatedPartyNpcIds);
  const presentIds = bundle.present_character_ids ?? [];
  const charRecords = bundle.character_records ?? {};
  const parentTurn = bundle.active_branch_turns?.[bundle.active_branch_turns.length - 1];
  const stickyParentActor = parentTurn?.actor_id;
  const hasLibraryPresent = presentIds.some(
    (id) => charRecords[id]?.character_scope !== "world_bundled"
  );

  for (const cid of presentIds) {
    const st = bundle.character_states?.[cid];
    if (
      st?.movement_plan?.appointments?.some(
        (a) => a.status === "ongoing" || a.status === "ongoing_partial"
      )
    ) {
      return false;
    }
    if (companionSet.has(cid)) continue;
    const rec = charRecords[cid];
    if (!rec || rec.character_scope !== "world_bundled" || !hasLibraryPresent) {
      return false;
    }
    if (stickyParentActor === cid) {
      return false;
    }
  }

  const parties = bundle.current_world_snapshot?.parties ?? [];
  for (const p of parties) {
    if (isControlledParty(p, bundle.campaign)) {
      if (
        p.movement_plan?.appointments?.some(
          (a) => a.status === "ongoing" || a.status === "ongoing_partial"
        )
      ) {
        return false;
      }
      continue;
    }
    if (p.location_id === activeLocId && !p.movement_plan?.in_transit) {
      return false;
    }
  }

  return true;
}

export function hasFastMoveClientBypass(params: {
  cleanDraftText: string;
  mergedProseGuidance: string | null | undefined;
  diceMode: DiceMode;
  stagedChoicesCount: number;
  whispersCount: number;
  hasActiveSlash: boolean;
}): boolean {
  const {
    cleanDraftText,
    mergedProseGuidance,
    diceMode,
    stagedChoicesCount,
    whispersCount,
    hasActiveSlash,
  } = params;
  return (
    cleanDraftText.trim().length > 0 ||
    Boolean(mergedProseGuidance) ||
    diceMode === "forced" ||
    stagedChoicesCount > 0 ||
    whispersCount > 0 ||
    hasActiveSlash
  );
}

/**
 * Evaluate whether an exit row should display the spoiler-safe Fast Move cue.
 * NEVER reads destination occupancy so hidden NPCs are never leaked.
 */
export function isExitFastTravelCueEligible(params: {
  nb: NeighborLocationView;
  bundle: CampaignStateBundle | null | undefined;
  coLocatedPartyNpcIds: readonly string[];
  fastMoveEnabled: boolean;
  hasClientBypass: boolean;
}): boolean {
  const { nb, bundle, coLocatedPartyNpcIds, fastMoveEnabled, hasClientBypass } = params;
  if (!fastMoveEnabled || hasClientBypass || !bundle) return false;
  if (nb.destination.is_visited === false) return false;
  if (!isOriginClearForFastTravelCue(bundle, coLocatedPartyNpcIds)) return false;

  const playerState = bundle.current_persona_turn_state;
  const persona = bundle.campaign?.persona_snapshot;
  const effPovId = resolveActivePovActorId(bundle.campaign);
  const povState = effPovId ? bundle.character_states?.[effPovId] : undefined;
  const playerItems = [
    ...(povState?.equipped ?? playerState?.equipped ?? persona?.equipped ?? []),
    ...(povState?.inventory ?? playerState?.inventory ?? persona?.inventory ?? []),
  ];
  const playerBypass = resolveActorBypassBlockedLinks({
    characterStates: bundle.character_states,
    activePovActorId: effPovId,
    personaTurnState: playerState,
  });

  const escortItems = [];
  const escortBypass = [];
  for (const cid of coLocatedPartyNpcIds) {
    const st = bundle.character_states?.[cid];
    if (!st) continue;
    escortItems.push(...(st.equipped ?? []), ...(st.inventory ?? []));
    if (st.movement_plan?.bypass_blocked_links) {
      escortBypass.push(...st.movement_plan.bypass_blocked_links);
    }
  }

  const access = resolvePlayerMapEdgeAccess({
    fromLocationId: bundle.active_location.id,
    toLocationId: nb.destination.id,
    baseIsBlocked: Boolean(nb.is_blocked),
    edgeBlockOverrides: bundle.current_world_snapshot?.edge_block_overrides,
    playerItems,
    playerBypassLinks: playerBypass,
    activePartyEscortItems: escortItems,
    activePartyEscortBypassLinks: escortBypass,
  });
  return access.traversable;
}

export type CoalescedTurnEntry =
  | { kind: "single"; turn: TurnNodeRecord; turnIdx: number }
  | { kind: "fast_travel_group"; turns: TurnNodeRecord[]; startTurnIdx: number };

/**
 * Group contiguous `__fast_travel__` turns inside an ordered turn list into collapsible runs.
 */
export function groupTurnsWithFastTravelRuns(
  items: readonly { turn: TurnNodeRecord; turnIdx: number }[]
): CoalescedTurnEntry[] {
  const out: CoalescedTurnEntry[] = [];
  let ftBuffer: TurnNodeRecord[] = [];
  let ftStartIdx = 0;

  const flush = () => {
    if (ftBuffer.length === 0) return;
    out.push({
      kind: "fast_travel_group",
      turns: ftBuffer,
      startTurnIdx: ftStartIdx,
    });
    ftBuffer = [];
  };

  for (const item of items) {
    if (isFastTravelTurn(item.turn)) {
      if (ftBuffer.length === 0) ftStartIdx = item.turnIdx;
      ftBuffer.push(item.turn);
    } else {
      flush();
      out.push({ kind: "single", turn: item.turn, turnIdx: item.turnIdx });
    }
  }
  flush();
  return out;
}

export type CoalescedFeedItem =
  | { kind: "chapter"; chapter: CampaignChapterRecord; turns: { turn: TurnNodeRecord; turnIdx: number }[] }
  | { kind: "turn"; turn: TurnNodeRecord; turnIdx: number }
  | { kind: "fast_travel_group"; turns: TurnNodeRecord[]; startTurnIdx: number };

/**
 * Coalesce unchaptered contiguous `__fast_travel__` turns inside top-level feed segments.
 */
export function coalesceFeedSegments(
  feedSegments: readonly (
    | { kind: "chapter"; chapter: CampaignChapterRecord; turns: { turn: TurnNodeRecord; turnIdx: number }[] }
    | { kind: "turn"; turn: TurnNodeRecord; turnIdx: number }
  )[]
): CoalescedFeedItem[] {
  const coalescedFeed: CoalescedFeedItem[] = [];
  let ftBuf: TurnNodeRecord[] = [];
  let ftStartIdx = 0;

  const flushFt = () => {
    if (ftBuf.length === 0) return;
    coalescedFeed.push({ kind: "fast_travel_group", turns: ftBuf, startTurnIdx: ftStartIdx });
    ftBuf = [];
  };

  for (const seg of feedSegments) {
    if (seg.kind === "turn" && isFastTravelTurn(seg.turn)) {
      if (ftBuf.length === 0) ftStartIdx = seg.turnIdx;
      ftBuf.push(seg.turn);
    } else {
      flushFt();
      if (seg.kind === "chapter") {
        coalescedFeed.push({ kind: "chapter", chapter: seg.chapter, turns: seg.turns });
      } else {
        coalescedFeed.push({ kind: "turn", turn: seg.turn, turnIdx: seg.turnIdx });
      }
    }
  }
  flushFt();
  return coalescedFeed;
}
