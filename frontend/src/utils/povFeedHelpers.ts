import type {
  CampaignChapterRecord,
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  TurnNodeRecord,
  TurnWitnessMode,
} from "../types";
import {
  resolveActivePovActorId,
  resolveCampaignPersonaActorId,
} from "./actorIdentity";
import {
  buildOffscreenDigestForSpan,
  type PovOffscreenDigest,
} from "./povDigestHelpers";
import { getActiveBranchTurnsCount } from "./turnTree";

export { buildOffscreenDigestForSpan, type PovOffscreenDigest, type TurnWitnessMode };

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
  viewerActorId: string | null | undefined,
  personaCharacterId?: string | null
): TurnWitnessMode {
  const cleanViewer = (viewerActorId ?? "").trim();
  if (!cleanViewer || turn.depth_index === 0) return "native";
  const cleanPersona = (personaCharacterId ?? "").trim();
  const turnPov = (turn.pov_actor_id ?? "").trim() || cleanPersona;
  if (!turnPov || turnPov === cleanViewer) return "native";

  const viewerState = turn.character_states?.[cleanViewer];
  const isNonWaypoint =
    turn.actor_id !== "__arrival__" && turn.actor_id !== "__fast_travel__";
  const isRemote =
    isNonWaypoint &&
    (Boolean(turn.pre_turn?.remote_comms_character_ids?.includes(cleanViewer)) ||
      Boolean(turn.pre_turn?.threshold_target_character_ids?.includes(cleanViewer)));
  const activeLocId = turn.world_snapshot?.active_location_id;

  if (viewerState?.join_meta) {
    const jm = viewerState.join_meta;
    if (jm.entry_mode === "arrived") {
      if (turn.depth_index <= jm.joined_at_depth) {
        return "unwitnessed";
      }
    } else if (turn.depth_index <= jm.joined_at_depth) {
      const jLoc = jm.join_location_id;
      if (
        !isNonWaypoint ||
        jm.witness_from_depth == null ||
        turn.depth_index < jm.witness_from_depth ||
        (Boolean(jLoc) && activeLocId !== jLoc && !isRemote)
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
  if (isRemote) {
    return "witnessed";
  }
  const viewerCog = turn.cognitions?.[cleanViewer];
  if (viewerCog && !viewerCog.skipped) {
    return "witnessed";
  }
  return "unwitnessed";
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
  /** Depth index of the cut anchor turn (when known from loaded turns, turn_tree, or chapters). */
  cutAnchorDepth: number | null;
  /** True when POV Cut is active but the cut anchor precedes loaded unchaptered turns. */
  hasOutOfWindowArchive: boolean;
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
    | "campaign"
    | "active_branch_turns"
    | "character_records"
    | "visible_locations"
    | "turn_tree"
    | "chapters"
  >;
  allCharacters?: readonly CharacterRecord[];
  visibleLocations?: readonly LocationNode[];
  gmUnlockLore: boolean;
  loadedChaptersById?: Readonly<Record<string, readonly TurnNodeRecord[]>>;
}): PovFeedProjection {
  const {
    bundle,
    allCharacters = [],
    visibleLocations,
    gmUnlockLore,
    loadedChaptersById,
  } = params;
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  const personaCharacterId = resolveCampaignPersonaActorId(bundle.campaign);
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
  const loadedChapterTurnLists = Object.values(loadedChaptersById ?? {});
  const treeNodes = (bundle.turn_tree ?? []).filter((n) => n.is_on_active_branch);
  const effectivePovOf = (node: {
    depth_index: number;
    pov_actor_id?: string | null;
  }) =>
    node.depth_index > 0
      ? (node.pov_actor_id ?? "").trim() || personaCharacterId || ""
      : "";

  const hasCrossPovTurns = Boolean(
    activePovActorId &&
      (turns.some((t) => {
        const p = effectivePovOf(t);
        return Boolean(p) && p !== activePovActorId;
      }) ||
        loadedChapterTurnLists.some((list) =>
          list.some((t) => {
            const p = effectivePovOf(t);
            return Boolean(p) && p !== activePovActorId;
          })
        ) ||
        treeNodes.some((n) => {
          const p = effectivePovOf(n);
          return Boolean(p) && p !== activePovActorId;
        }))
  );
  const explicitCutAnchorId = bundle.campaign.pov_cut_anchor_turn_id?.trim() || null;
  const hasCrossPovHistory = hasCrossPovTurns || Boolean(explicitCutAnchorId);

  const emptyProjection: PovFeedProjection = {
    activePovActorId,
    activePovName,
    hasCrossPovHistory,
    isPovCutActive: false,
    cutAnchorTurnId: explicitCutAnchorId,
    cutAnchorDepth: null,
    hasOutOfWindowArchive: false,
    archiveOriginalPovLabels: [],
    archiveEntries: [],
    archivedTurnIds: new Set<string>(),
    digestByFirstTurnId: new Map<string, PovOffscreenDigest>(),
    suppressedUnwitnessedTurnIds: new Set<string>(),
  };

  if (!activePovActorId || gmUnlockLore || !hasCrossPovHistory) {
    return emptyProjection;
  }

  const replayMode = bundle.campaign.pov_replay_mode ?? "replay";
  let cutEndIdx = -1;
  let cutAnchorDepth: number | null = null;
  if (explicitCutAnchorId) {
    cutEndIdx = turns.findIndex((t) => t.id === explicitCutAnchorId);
    if (cutEndIdx >= 0) {
      cutAnchorDepth = turns[cutEndIdx].depth_index;
    } else {
      const treeMatch =
        treeNodes.find((n) => n.id === explicitCutAnchorId) ??
        (bundle.turn_tree ?? []).find((n) => n.id === explicitCutAnchorId);
      if (treeMatch) {
        cutAnchorDepth = treeMatch.depth_index;
      } else {
        for (const chTurns of loadedChapterTurnLists) {
          const m = chTurns.find((t) => t.id === explicitCutAnchorId);
          if (m) {
            cutAnchorDepth = m.depth_index;
            break;
          }
        }
      }
    }
  }
  if (cutEndIdx < 0 && cutAnchorDepth === null) {
    for (let i = turns.length - 1; i >= 0; i -= 1) {
      const t = turns[i];
      const tPov = effectivePovOf(t);
      if (tPov && tPov !== activePovActorId) {
        cutEndIdx = i;
        cutAnchorDepth = t.depth_index;
        break;
      }
    }
  }
  if (cutEndIdx < 0 && cutAnchorDepth === null && treeNodes.length > 0) {
    for (let i = treeNodes.length - 1; i >= 0; i -= 1) {
      const n = treeNodes[i];
      const nPov = effectivePovOf(n);
      if (nPov && nPov !== activePovActorId) {
        cutAnchorDepth = n.depth_index;
        break;
      }
    }
  }

  const isPovCutActive =
    replayMode === "cut" &&
    (cutEndIdx >= 0 || cutAnchorDepth !== null || Boolean(explicitCutAnchorId));
  const archiveTurns = isPovCutActive
    ? cutEndIdx >= 0
      ? turns.slice(0, cutEndIdx + 1)
      : cutAnchorDepth !== null
        ? turns.filter((t) => t.depth_index <= cutAnchorDepth)
        : []
    : [];
  const postCutTurns = isPovCutActive
    ? cutEndIdx >= 0
      ? turns.slice(cutEndIdx + 1)
      : cutAnchorDepth !== null
        ? turns.filter((t) => t.depth_index > cutAnchorDepth)
        : turns
    : turns;
  const hasOutOfWindowArchive = Boolean(
    isPovCutActive &&
      cutEndIdx < 0 &&
      (Boolean(explicitCutAnchorId) || cutAnchorDepth !== null)
  );

  const archivedTurnIds = new Set<string>();
  const archiveEntries: PovArchiveEntry[] = [];
  const archiveLabelsSeen = new Set<string>();
  const archiveOriginalPovLabels: string[] = [];

  const personaFallbackLabel =
    bundle.campaign.persona_snapshot?.name?.trim() || "Persona";
  const resolveOriginalLabel = (rawPovId: string | null | undefined) => {
    const origPovId = (rawPovId ?? "").trim() || (personaCharacterId ?? "");
    return (
      (origPovId && actorNameMap[origPovId]) ||
      (origPovId && personaCharacterId && origPovId === personaCharacterId
        ? personaFallbackLabel
        : activePovName)
    );
  };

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
    const wMode = classifyTurnWitnessMode(t, activePovActorId, personaCharacterId);
    if (wMode === "unwitnessed") {
      unwitnessedRun.push(t);
    } else {
      flushArchiveUnwitnessed();
      const origLabel = resolveOriginalLabel(t.pov_actor_id);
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

  if (isPovCutActive && archiveOriginalPovLabels.length === 0 && cutAnchorDepth !== null) {
    for (const node of treeNodes) {
      if (node.depth_index <= 0 || node.depth_index > cutAnchorDepth) continue;
      const nPov = effectivePovOf(node);
      if (!nPov || nPov === activePovActorId) continue;
      const lbl = resolveOriginalLabel(node.pov_actor_id);
      if (lbl && !archiveLabelsSeen.has(lbl)) {
        archiveLabelsSeen.add(lbl);
        archiveOriginalPovLabels.push(lbl);
      }
    }
    if (archiveOriginalPovLabels.length === 0) {
      for (const chTurns of loadedChapterTurnLists) {
        for (const t of chTurns) {
          if (t.depth_index <= 0 || t.depth_index > cutAnchorDepth) continue;
          const tPov = effectivePovOf(t);
          if (!tPov || tPov === activePovActorId) continue;
          const lbl = resolveOriginalLabel(t.pov_actor_id);
          if (lbl && !archiveLabelsSeen.has(lbl)) {
            archiveLabelsSeen.add(lbl);
            archiveOriginalPovLabels.push(lbl);
          }
        }
      }
    }
  }

  const digestByFirstTurnId = new Map<string, PovOffscreenDigest>();
  const suppressedUnwitnessedTurnIds = new Set<string>();
  const collectUnwitnessedSpans = (list: readonly TurnNodeRecord[]) => {
    let run: TurnNodeRecord[] = [];
    const flushRun = () => {
      if (run.length === 0) return;
      const digest = buildOffscreenDigestForSpan(run, activePovActorId, locNameMap);
      digestByFirstTurnId.set(run[0].id, digest);
      for (let i = 1; i < run.length; i += 1) {
        suppressedUnwitnessedTurnIds.add(run[i].id);
      }
      run = [];
    };
    for (const t of list) {
      const wMode = classifyTurnWitnessMode(t, activePovActorId, personaCharacterId);
      if (wMode === "unwitnessed") {
        run.push(t);
      } else {
        flushRun();
      }
    }
    flushRun();
  };

  collectUnwitnessedSpans(postCutTurns);

  const activeBranchTurnIds = new Set(turns.map((t) => t.id));
  for (const chTurns of loadedChapterTurnLists) {
    const extraTurns = chTurns.filter((t) => !activeBranchTurnIds.has(t.id));
    if (extraTurns.length === 0) continue;
    if (isPovCutActive && cutAnchorDepth !== null) {
      collectUnwitnessedSpans(extraTurns.filter((t) => t.depth_index <= cutAnchorDepth));
      collectUnwitnessedSpans(extraTurns.filter((t) => t.depth_index > cutAnchorDepth));
    } else {
      collectUnwitnessedSpans(extraTurns);
    }
  }

  return {
    activePovActorId,
    activePovName,
    hasCrossPovHistory,
    isPovCutActive,
    cutAnchorTurnId: cutEndIdx >= 0 ? turns[cutEndIdx]?.id ?? null : explicitCutAnchorId,
    cutAnchorDepth,
    hasOutOfWindowArchive,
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
  preferCanonical?: boolean;
  allCharacters?: readonly CharacterRecord[];
}): ResolvedTurnPovDisplay {
  const { turn, bundle, preferCanonical = false, allCharacters = [] } = params;
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  const personaCharacterId = resolveCampaignPersonaActorId(bundle.campaign);
  const witnessMode = classifyTurnWitnessMode(
    turn,
    activePovActorId,
    personaCharacterId
  );
  const replayMode = bundle.campaign.pov_replay_mode ?? "replay";
  const rawView = bundle.pov_views_by_turn_id?.[turn.id] ?? null;
  const matchesActiveViewer = Boolean(
    rawView &&
      (!activePovActorId ||
        !rawView.viewer_actor_id ||
        rawView.viewer_actor_id === activePovActorId)
  );
  const povView = matchesActiveViewer ? rawView : null;
  const hasCachedPovView = Boolean(povView && povView.pov_prose?.trim());

  const originalPovBadge = resolvePovActorBadge({
    povActorId:
      turn.pov_actor_id ?? (turn.depth_index > 0 ? personaCharacterId : null),
    campaign: bundle.campaign,
    characterRecords: bundle.character_records,
    allCharacters,
  });
  const originalPovLabel = originalPovBadge?.label ?? null;

  const isRewrittenView =
    !preferCanonical &&
    Boolean(activePovActorId) &&
    witnessMode === "witnessed" &&
    replayMode === "replay" &&
    hasCachedPovView;

  return {
    witnessMode,
    isRewrittenView,
    displayProse: isRewrittenView
      ? (povView!.pov_prose ?? turn.raw_prose)
      : turn.raw_prose,
    displayUserMessage:
      isRewrittenView && povView!.pov_action_summary?.trim()
        ? povView!.pov_action_summary
        : turn.user_message,
    originalPovLabel,
    originalPovBadge,
    hasCachedPovView,
    povViewModelName: isRewrittenView ? povView?.model_name || null : null,
  };
}

/** Collect deduplicated loaded turns across active branch and expanded slim chapters in depth order. */
function collectLoadedWitnessedTurns(
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "active_branch_turns" | "pov_views_by_turn_id"
  >,
  loadedChaptersById?: Readonly<Record<string, readonly TurnNodeRecord[]>>
): {
  witnessed: TurnNodeRecord[];
  activePovActorId: string | null;
} {
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  if (!activePovActorId) {
    return { witnessed: [], activePovActorId: null };
  }
  const personaCharacterId = resolveCampaignPersonaActorId(bundle.campaign);
  const byId = new Map<string, TurnNodeRecord>();
  for (const list of Object.values(loadedChaptersById ?? {})) {
    for (const t of list) {
      byId.set(t.id, t);
    }
  }
  for (const t of bundle.active_branch_turns ?? []) {
    byId.set(t.id, t);
  }
  const sorted = Array.from(byId.values()).sort(
    (a, b) => a.depth_index - b.depth_index
  );
  const witnessed = sorted.filter(
    (t) =>
      t.depth_index > 0 &&
      t.actor_id !== "__arrival__" &&
      t.actor_id !== "__fast_travel__" &&
      classifyTurnWitnessMode(t, activePovActorId, personaCharacterId) ===
        "witnessed"
  );
  return { witnessed, activePovActorId };
}

/** Count loaded witnessed prose turns missing a cached `TurnPovViewRecord` for the active POV. */
export function countUncachedWitnessedTurns(
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "active_branch_turns" | "pov_views_by_turn_id"
  >,
  gmUnlockLore: boolean,
  loadedChaptersById?: Readonly<Record<string, readonly TurnNodeRecord[]>>
): number {
  if (gmUnlockLore) return 0;
  const { witnessed, activePovActorId } = collectLoadedWitnessedTurns(
    bundle,
    loadedChaptersById
  );
  if (!activePovActorId) return 0;
  const views = bundle.pov_views_by_turn_id ?? {};
  let missing = 0;
  for (const t of witnessed) {
    const existing = views[t.id];
    if (
      !existing ||
      existing.viewer_actor_id !== activePovActorId ||
      !existing.pov_prose?.trim()
    ) {
      missing += 1;
    }
  }
  return missing;
}

/** Resolve the optimal replay scope and `beforeTurnId` for `"Rewrite earlier turns"`. */
export function resolveBackfillReplayRequest(
  bundle: Pick<
    CampaignStateBundle,
    | "campaign"
    | "active_branch_turns"
    | "pov_views_by_turn_id"
    | "turn_tree"
    | "turn_window"
    | "chapters"
  >,
  gmUnlockLore: boolean,
  loadedChaptersById?: Readonly<Record<string, readonly TurnNodeRecord[]>>
): {
  scope: "recent_window" | "earlier_backfill" | "all_from_cut";
  recentLimit: number;
  beforeTurnId?: string | null;
} {
  if (gmUnlockLore) {
    return { scope: "earlier_backfill", recentLimit: 20 };
  }
  const { witnessed, activePovActorId } = collectLoadedWitnessedTurns(
    bundle,
    loadedChaptersById
  );
  if (!activePovActorId) {
    return { scope: "earlier_backfill", recentLimit: 20 };
  }
  const views = bundle.pov_views_by_turn_id ?? {};
  const isCached = (t: TurnNodeRecord) => {
    const existing = views[t.id];
    return Boolean(
      existing &&
        existing.viewer_actor_id === activePovActorId &&
        existing.pov_prose?.trim()
    );
  };
  const earliestRewritten = witnessed.find((t) => isCached(t)) ?? null;
  const unrewritten = witnessed.filter((t) => !isCached(t));
  const totalBranchCount = getActiveBranchTurnsCount(bundle as CampaignStateBundle);

  if (unrewritten.length === 0) {
    return {
      scope: "earlier_backfill",
      recentLimit: 20,
      beforeTurnId: earliestRewritten?.id ?? null,
    };
  }
  if (totalBranchCount <= 20) {
    return { scope: "recent_window", recentLimit: 20 };
  }
  if (
    earliestRewritten &&
    unrewritten.every((t) => t.depth_index < earliestRewritten.depth_index)
  ) {
    return {
      scope: "earlier_backfill",
      recentLimit: 20,
      beforeTurnId: earliestRewritten.id,
    };
  }
  return { scope: "all_from_cut", recentLimit: 20 };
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
