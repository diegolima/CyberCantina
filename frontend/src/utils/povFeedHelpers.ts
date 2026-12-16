import type {
  CampaignChapterRecord,
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  MovementEvent,
  PartyRecord,
  TurnNodeRecord,
  TurnWitnessMode,
} from "../types";
import { resolveActivePovActorId } from "./actorIdentity";

export type { TurnWitnessMode };

export interface PovActorBadgeMeta {
  actorId: string;
  label: string;
  color: string;
  bgColor: string;
  borderColor: string;
}

const POV_BADGE_PALETTE: ReadonlyArray<{
  color: string;
  bgColor: string;
  borderColor: string;
}> = [
  {
    color: "#34d399",
    bgColor: "rgba(16, 185, 129, 0.14)",
    borderColor: "rgba(16, 185, 129, 0.45)",
  },
  {
    color: "#38bdf8",
    bgColor: "rgba(56, 189, 248, 0.14)",
    borderColor: "rgba(56, 189, 248, 0.45)",
  },
  {
    color: "#fbbf24",
    bgColor: "rgba(245, 158, 11, 0.14)",
    borderColor: "rgba(245, 158, 11, 0.45)",
  },
  {
    color: "#c084fc",
    bgColor: "rgba(168, 85, 247, 0.14)",
    borderColor: "rgba(168, 85, 247, 0.45)",
  },
  {
    color: "#fb7185",
    bgColor: "rgba(244, 63, 94, 0.14)",
    borderColor: "rgba(244, 63, 94, 0.45)",
  },
];

function hashActorId(actorId: string): number {
  let h = 0;
  for (let i = 0; i < actorId.length; i += 1) {
    h = (h * 31 + actorId.charCodeAt(i)) >>> 0;
  }
  return h;
}

/** Resolve deterministic color and display label for a turn's `pov_actor_id`. */
export function resolvePovActorBadge(params: {
  povActorId?: string | null;
  campaign?: Pick<CampaignRecord, "persona_character_id" | "persona_snapshot"> | null;
  characterRecords?: Readonly<Record<string, CharacterRecord>> | null;
  allCharacters?: readonly CharacterRecord[];
}): PovActorBadgeMeta | null {
  const cleanId = (params.povActorId ?? "").trim();
  if (!cleanId) return null;
  const personaCharId = params.campaign?.persona_character_id?.trim() || null;
  const isPersona = Boolean(personaCharId && cleanId === personaCharId);
  const rec =
    params.characterRecords?.[cleanId] ??
    params.allCharacters?.find((c) => c.id === cleanId);
  const label = isPersona
    ? params.campaign?.persona_snapshot?.name?.trim() ||
      rec?.name?.trim() ||
      "Persona"
    : rec?.name?.trim() || cleanId;
  const swatch = isPersona
    ? POV_BADGE_PALETTE[0]
    : POV_BADGE_PALETTE[1 + (hashActorId(cleanId) % (POV_BADGE_PALETTE.length - 1))];
  return {
    actorId: cleanId,
    label,
    ...swatch,
  };
}

/** Build an actorId -> displayName lookup map from campaign records & characters. */
export function buildPovActorNameMap(
  bundle: Pick<CampaignStateBundle, "campaign" | "character_records">,
  allCharacters: readonly CharacterRecord[] = []
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const ch of allCharacters) {
    if (ch.id && ch.name) out[ch.id] = ch.name;
  }
  for (const ch of Object.values(bundle.character_records ?? {})) {
    if (ch?.id && ch?.name) out[ch.id] = ch.name;
  }
  const personaCharId = bundle.campaign.persona_character_id?.trim();
  const personaName = bundle.campaign.persona_snapshot?.name?.trim();
  if (personaCharId && personaName) {
    out[personaCharId] = personaName;
  }
  return out;
}

/** Classify whether `viewerActorId` experienced a turn natively, witnessed it, or was offscreen. */
export function classifyTurnWitnessMode(
  turn: Pick<
    TurnNodeRecord,
    | "depth_index"
    | "actor_id"
    | "pov_actor_id"
    | "world_snapshot"
    | "character_states"
    | "pre_turn"
    | "cognitions"
  >,
  viewerActorId: string | null | undefined
): TurnWitnessMode {
  const cleanViewer = (viewerActorId ?? "").trim();
  if (!cleanViewer || turn.depth_index === 0) return "native";
  const turnPov = (turn.pov_actor_id ?? "").trim();
  if (!turnPov || turnPov === cleanViewer) return "native";

  const viewerState = turn.character_states?.[cleanViewer];
  const isNonWaypoint = turn.actor_id !== "__arrival__" && turn.actor_id !== "__fast_travel__";
  if (viewerState?.join_meta) {
    const jm = viewerState.join_meta;
    if (jm.entry_mode === "arrived") {
      if (turn.depth_index <= jm.joined_at_depth) {
        return "unwitnessed";
      }
    } else if (turn.depth_index <= jm.joined_at_depth) {
      if (
        !isNonWaypoint ||
        jm.witness_from_depth == null ||
        turn.depth_index < jm.witness_from_depth
      ) {
        return "unwitnessed";
      }
      return "witnessed";
    }
  }

  const parties = turn.world_snapshot?.parties ?? [];
  const inTransitByPlan = Boolean(viewerState?.movement_plan?.in_transit);
  const inTransitByParty = parties.some(
    (p) => p.member_ids.includes(cleanViewer) && Boolean(p.movement_plan?.in_transit)
  );
  const isViewerInTransit =
    turn.actor_id !== cleanViewer && (inTransitByPlan || inTransitByParty);

  const activeLocId = turn.world_snapshot?.active_location_id;
  if (
    !isViewerInTransit &&
    (turn.actor_id === cleanViewer ||
      (Boolean(viewerState?.current_location_id && activeLocId) &&
        viewerState?.current_location_id === activeLocId))
  ) {
    return "witnessed";
  }

  if (!isNonWaypoint) {
    return "unwitnessed";
  }

  if (turn.pre_turn?.remote_comms_character_ids?.includes(cleanViewer)) {
    return "witnessed";
  }
  if (turn.pre_turn?.threshold_target_character_ids?.includes(cleanViewer)) {
    return "witnessed";
  }
  const viewerCog = turn.cognitions?.[cleanViewer];
  if (viewerCog && !viewerCog.skipped) {
    return "witnessed";
  }
  return "unwitnessed";
}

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

export type PovArchiveEntry =
  | {
      kind: "turn";
      turn: TurnNodeRecord;
      originalPovLabel: string;
    }
  | {
      kind: "digest";
      digest: PovOffscreenDigest;
    };

export interface PovFeedProjection {
  activePovActorId: string | null;
  activePovName: string;
  hasCrossPovHistory: boolean;
  /** True when prior witnessed turns are collapsed into a POV Cut archive. */
  isPovCutActive: boolean;
  /** ID of the last turn before the active POV cutover (or null if none). */
  cutAnchorTurnId: string | null;
  /** Names of original POVs represented inside the collapsed archive. */
  archiveOriginalPovLabels: string[];
  /** Collapsed archive items (witnessed turns + offscreen digests) before the active POV cut. */
  archiveEntries: PovArchiveEntry[];
  /** Turn IDs rendered inside the archive (to exclude from the main post-cut feed). */
  archivedTurnIds: ReadonlySet<string>;
  /** In the main post-cut feed, maps the first turn of each unwitnessed span to its digest. */
  digestByFirstTurnId: ReadonlyMap<string, PovOffscreenDigest>;
  /** Turn IDs suppressed from normal TurnCard rendering because they belong to a collapsed digest. */
  suppressedUnwitnessedTurnIds: ReadonlySet<string>;
}

export function computePovFeedProjection(params: {
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "active_branch_turns" | "character_records" | "visible_locations"
  >;
  allCharacters?: readonly CharacterRecord[];
  visibleLocations?: readonly LocationNode[];
  gmUnlockLore: boolean;
}): PovFeedProjection {
  const { bundle, allCharacters = [], visibleLocations, gmUnlockLore } = params;
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  const actorNameMap = buildPovActorNameMap(bundle, allCharacters);
  const activePovName =
    (activePovActorId && actorNameMap[activePovActorId]) ||
    bundle.campaign.persona_snapshot?.name?.trim() ||
    "Protagonist";

  const locNameMap: Record<string, string> = {};
  for (const loc of visibleLocations ?? bundle.visible_locations ?? []) {
    locNameMap[loc.id] = loc.name;
  }

  const turns = bundle.active_branch_turns ?? [];
  const hasCrossPovTurns = Boolean(
    activePovActorId &&
      turns.some(
        (t) =>
          t.depth_index > 0 &&
          Boolean(t.pov_actor_id?.trim()) &&
          t.pov_actor_id?.trim() !== activePovActorId
      )
  );
  const explicitCutAnchorId = bundle.campaign.pov_cut_anchor_turn_id?.trim() || null;
  const hasCrossPovHistory = hasCrossPovTurns || Boolean(explicitCutAnchorId);

  const emptyProjection: PovFeedProjection = {
    activePovActorId,
    activePovName,
    hasCrossPovHistory,
    isPovCutActive: false,
    cutAnchorTurnId: explicitCutAnchorId,
    archiveOriginalPovLabels: [],
    archiveEntries: [],
    archivedTurnIds: new Set<string>(),
    digestByFirstTurnId: new Map<string, PovOffscreenDigest>(),
    suppressedUnwitnessedTurnIds: new Set<string>(),
  };

  if (!activePovActorId || gmUnlockLore || !hasCrossPovHistory || turns.length === 0) {
    return emptyProjection;
  }

  const replayMode = bundle.campaign.pov_replay_mode ?? "cut";
  // Determine cut index: either explicit anchor turn index, or last non-native POV turn index.
  let cutEndIdx = -1;
  if (explicitCutAnchorId) {
    cutEndIdx = turns.findIndex((t) => t.id === explicitCutAnchorId);
  }
  if (cutEndIdx < 0) {
    for (let i = turns.length - 1; i >= 0; i -= 1) {
      const t = turns[i];
      if (t.depth_index > 0 && t.pov_actor_id && t.pov_actor_id !== activePovActorId) {
        cutEndIdx = i;
        break;
      }
    }
  }

  const isPovCutActive = replayMode === "cut" && cutEndIdx >= 0;
  const archiveTurns = isPovCutActive ? turns.slice(0, cutEndIdx + 1) : [];
  const postCutTurns = isPovCutActive ? turns.slice(cutEndIdx + 1) : turns;

  const archivedTurnIds = new Set<string>();
  const archiveEntries: PovArchiveEntry[] = [];
  const archiveLabelsSeen = new Set<string>();
  const archiveOriginalPovLabels: string[] = [];

  let unwitnessedRun: TurnNodeRecord[] = [];
  const flushArchiveUnwitnessed = () => {
    if (unwitnessedRun.length === 0) return;
    archiveEntries.push({
      kind: "digest",
      digest: buildOffscreenDigestForSpan(unwitnessedRun, activePovActorId, locNameMap),
    });
    unwitnessedRun = [];
  };

  for (const t of archiveTurns) {
    archivedTurnIds.add(t.id);
    const wMode = classifyTurnWitnessMode(t, activePovActorId);
    if (wMode === "unwitnessed") {
      unwitnessedRun.push(t);
    } else {
      flushArchiveUnwitnessed();
      const origPovId = (t.pov_actor_id ?? "").trim();
      const origLabel =
        (origPovId && actorNameMap[origPovId]) || activePovName;
      if (origLabel && !archiveLabelsSeen.has(origLabel)) {
        archiveLabelsSeen.add(origLabel);
        archiveOriginalPovLabels.push(origLabel);
      }
      archiveEntries.push({
        kind: "turn",
        turn: t,
        originalPovLabel: origLabel,
      });
    }
  }
  flushArchiveUnwitnessed();

  const digestByFirstTurnId = new Map<string, PovOffscreenDigest>();
  const suppressedUnwitnessedTurnIds = new Set<string>();
  let mainUnwitnessed: TurnNodeRecord[] = [];
  const flushMainUnwitnessed = () => {
    if (mainUnwitnessed.length === 0) return;
    const digest = buildOffscreenDigestForSpan(mainUnwitnessed, activePovActorId, locNameMap);
    digestByFirstTurnId.set(mainUnwitnessed[0].id, digest);
    for (let i = 1; i < mainUnwitnessed.length; i += 1) {
      suppressedUnwitnessedTurnIds.add(mainUnwitnessed[i].id);
    }
    mainUnwitnessed = [];
  };

  for (const t of postCutTurns) {
    const wMode = classifyTurnWitnessMode(t, activePovActorId);
    if (wMode === "unwitnessed") {
      mainUnwitnessed.push(t);
    } else {
      flushMainUnwitnessed();
    }
  }
  flushMainUnwitnessed();

  return {
    activePovActorId,
    activePovName,
    hasCrossPovHistory,
    isPovCutActive,
    cutAnchorTurnId: cutEndIdx >= 0 ? turns[cutEndIdx]?.id ?? null : explicitCutAnchorId,
    archiveOriginalPovLabels,
    archiveEntries,
    archivedTurnIds,
    digestByFirstTurnId,
    suppressedUnwitnessedTurnIds,
  };
}

export interface ResolvedTurnPovDisplay {
  witnessMode: TurnWitnessMode;
  isRewrittenView: boolean;
  displayProse: string;
  displayUserMessage: string;
  originalPovLabel: string | null;
  originalPovBadge: PovActorBadgeMeta | null;
  hasCachedPovView: boolean;
  povViewModelName: string | null;
}

/** Resolve active-POV display prose, action summary, and provenance badge for a TurnCard. */
export function resolveEffectiveTurnPovDisplay(params: {
  turn: TurnNodeRecord;
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "character_records" | "pov_views_by_turn_id"
  >;
  gmUnlockLore: boolean;
  allCharacters?: readonly CharacterRecord[];
}): ResolvedTurnPovDisplay {
  const { turn, bundle, gmUnlockLore, allCharacters = [] } = params;
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  const witnessMode = classifyTurnWitnessMode(turn, activePovActorId);
  const replayMode = bundle.campaign.pov_replay_mode ?? "cut";
  const rawView = bundle.pov_views_by_turn_id?.[turn.id] ?? null;
  const matchesActiveViewer = Boolean(
    rawView &&
      (!activePovActorId ||
        !rawView.viewer_actor_id ||
        rawView.viewer_actor_id === activePovActorId)
  );
  const povView = matchesActiveViewer ? rawView : null;
  const hasCachedPovView = Boolean(povView && povView.pov_prose.trim());

  const originalPovBadge = resolvePovActorBadge({
    povActorId: turn.pov_actor_id,
    campaign: bundle.campaign,
    characterRecords: bundle.character_records,
    allCharacters,
  });
  const originalPovLabel = originalPovBadge?.label ?? null;

  const isRewrittenView =
    !gmUnlockLore &&
    Boolean(activePovActorId) &&
    witnessMode === "witnessed" &&
    replayMode === "replay" &&
    hasCachedPovView;

  return {
    witnessMode,
    isRewrittenView,
    displayProse: isRewrittenView ? povView!.pov_prose : turn.raw_prose,
    displayUserMessage:
      isRewrittenView && povView!.pov_action_summary.trim()
        ? povView!.pov_action_summary
        : turn.user_message,
    originalPovLabel,
    originalPovBadge,
    hasCachedPovView,
    povViewModelName: isRewrittenView ? povView?.model_name || null : null,
  };
}

/** Count loaded witnessed prose turns missing a cached `TurnPovViewRecord` for the active POV. */
export function countUncachedWitnessedTurns(
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "active_branch_turns" | "pov_views_by_turn_id"
  >,
  gmUnlockLore: boolean
): number {
  if (gmUnlockLore) return 0;
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  if (!activePovActorId) return 0;
  const views = bundle.pov_views_by_turn_id ?? {};
  let missing = 0;
  for (const t of bundle.active_branch_turns ?? []) {
    if (
      t.depth_index <= 0 ||
      t.actor_id === "__arrival__" ||
      t.actor_id === "__fast_travel__"
    ) {
      continue;
    }
    if (classifyTurnWitnessMode(t, activePovActorId) !== "witnessed") {
      continue;
    }
    const existing = views[t.id];
    if (
      !existing ||
      existing.viewer_actor_id !== activePovActorId ||
      !existing.pov_prose.trim()
    ) {
      missing += 1;
    }
  }
  return missing;
}

/** Resolve ordered unique POV actor badges represented inside a chapter's turn span. */
export function resolveChapterPovBadges(params: {
  chapter: Pick<CampaignChapterRecord, "start_turn_depth" | "end_turn_depth">;
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "turn_tree" | "active_branch_turns" | "character_records"
  >;
  allCharacters?: readonly CharacterRecord[];
}): PovActorBadgeMeta[] {
  const { chapter, bundle, allCharacters = [] } = params;
  const treeNodes = (bundle.turn_tree ?? []).filter((n) => n.is_on_active_branch);
  const sourceTurns =
    treeNodes.length > 0 ? treeNodes : bundle.active_branch_turns ?? [];
  const seen = new Set<string>();
  const out: PovActorBadgeMeta[] = [];

  for (const node of sourceTurns) {
    if (
      node.depth_index === 0 ||
      node.depth_index < chapter.start_turn_depth ||
      node.depth_index > chapter.end_turn_depth
    ) {
      continue;
    }
    const povId = (node.pov_actor_id ?? "").trim();
    if (!povId || seen.has(povId)) continue;
    seen.add(povId);
    const badge = resolvePovActorBadge({
      povActorId: povId,
      campaign: bundle.campaign,
      characterRecords: bundle.character_records,
      allCharacters,
    });
    if (badge) out.push(badge);
  }
  return out;
}
