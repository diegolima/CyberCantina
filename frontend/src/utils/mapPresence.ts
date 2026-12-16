import {
  type CampaignStateBundle,
  type CharacterMapFocusTarget,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationEdge,
  type LocationNode,
  type PartyRecord,
} from "../types";
import {
  filterOutControlledMemberIds,
  isControlledActorId,
  isControlledParty,
  resolveActivePovActorId,
  resolveBundleDiscoveredState,
  resolveCampaignPersonaActorId,
  type PovActorContext,
} from "./actorIdentity";
import {
  addUnitToTransitBucket,
  canonicalLocationPairKey,
  computeFullMapTransitBadgePoint,
  computeMinimapHoverHighlight,
  computeMinimapTransitBadgePoint,
  formatOccupantsSummaryText,
  projectFullMapPresence,
  type MapOccupantItem,
  type MapTransitBucket,
  type MapTransitUnit,
  type MinimapHoverHighlight,
  type ProjectedMapPresenceModel,
  type VisibleMapPresenceModel,
} from "./mapPresenceProjection";
import {
  buildRevealedEdgeSetAndPairs,
  computeNonSecretReachableLocationIds,
  isCharacterInTransit,
  isMovementEdgeRevealed,
} from "./movementHelpers";
import { isBundledCharacterVisibleOnMapOrElsewhere } from "./bundledCastVisibility";

export {
  canonicalLocationPairKey,
  computeFullMapTransitBadgePoint,
  computeMinimapHoverHighlight,
  computeMinimapTransitBadgePoint,
  formatOccupantsSummaryText,
  projectFullMapPresence,
  type MapOccupantItem,
  type MapTransitBucket,
  type MapTransitUnit,
  type MinimapHoverHighlight,
  type ProjectedMapPresenceModel,
  type VisibleMapPresenceModel,
};

export interface CharacterMapVisibilityResult {
  isVisibleOnMap: boolean;
  isInTransit: boolean;
  safeElsewhereLocationName?: string;
  mapFocusTarget: CharacterMapFocusTarget | null;
}

function buildPartyLookup(
  parties: readonly PartyRecord[],
  povContext?: PovActorContext
): Map<string, PartyRecord> {
  const partyByMemberId = new Map<string, PartyRecord>();
  for (const p of parties) {
    for (const mid of p.member_ids) {
      if (isControlledActorId(mid, povContext)) continue;
      if (!partyByMemberId.has(mid)) {
        partyByMemberId.set(mid, p);
      }
    }
  }
  return partyByMemberId;
}

function findVisibleTransitEdge(
  fromId: string,
  toId: string,
  visibleEdges: readonly LocationEdge[],
  allEdges: readonly LocationEdge[],
  unlockLore: boolean
): LocationEdge | undefined {
  const exactVisible = visibleEdges.find(
    (e) => e.from_location_id === fromId && e.to_location_id === toId
  );
  if (exactVisible) return exactVisible;
  if (unlockLore) {
    return (
      allEdges.find(
        (e) => e.from_location_id === fromId && e.to_location_id === toId
      ) ??
      allEdges.find(
        (e) => e.from_location_id === toId && e.to_location_id === fromId
      )
    );
  }
  return undefined;
}

function formatTransitUnitSummary(
  unitLabel: string,
  memberNames: readonly string[],
  fromName: string,
  toName: string,
  unitKind: "party" | "solo"
): string {
  const leg = `${fromName} → ${toName}`;
  if (unitKind === "party" && memberNames.length > 0) {
    return `${unitLabel} (${memberNames.join(", ")}) · ${leg}`;
  }
  return `${unitLabel} · ${leg}`;
}

function tryBuildVisibleTransitUnit(params: {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  memberIds: string[];
  waypoints: readonly string[];
  visibleEdges: readonly LocationEdge[];
  allEdges: readonly LocationEdge[];
  unlockLore: boolean;
  isLocationVisible: (locId: string | null | undefined) => boolean;
  characterRecords: Record<string, CharacterRecord>;
  locById: ReadonlyMap<string, LocationNode>;
}): MapTransitUnit | null {
  const {
    unitKind,
    unitId,
    unitLabel,
    memberIds,
    waypoints,
    visibleEdges,
    allEdges,
    unlockLore,
    isLocationVisible,
    characterRecords,
    locById,
  } = params;
  if (waypoints.length < 2) return null;
  const fromId = waypoints[0];
  const toId = waypoints[1];
  const matchingEdge = findVisibleTransitEdge(fromId, toId, visibleEdges, allEdges, unlockLore);
  const legVisible =
    unlockLore || (isLocationVisible(fromId) && isLocationVisible(toId) && Boolean(matchingEdge));
  if (!legVisible) return null;
  const memberNames = memberIds.map((mid) => characterRecords[mid]?.name || mid);
  const fromName = locById.get(fromId)?.name || fromId;
  const toName = locById.get(toId)?.name || toId;
  return {
    unitKind,
    unitId,
    unitLabel,
    memberIds,
    memberNames,
    fromId,
    toId,
    edgeId: matchingEdge?.id,
    pairKey: canonicalLocationPairKey(fromId, toId),
    summaryLabel: formatTransitUnitSummary(unitLabel, memberNames, fromName, toName, unitKind),
  };
}

export function computeVisibleMapPresence(params: {
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  parties: readonly PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords?: Record<string, CharacterRecord>;
  activeLocationId: string;
  unlockLore: boolean;
  revealedEdgeIds?: readonly string[];
  visitedLocationIds?: readonly string[];
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
}): VisibleMapPresenceModel {
  const {
    locations,
    edges,
    parties,
    characterStates,
    characterRecords = {},
    activeLocationId,
    unlockLore,
    revealedEdgeIds = [],
    visitedLocationIds,
    activePovActorId = null,
    personaCharacterId = null,
  } = params;
  const povContext: PovActorContext = {
    active_pov_actor_id: activePovActorId,
    persona_character_id: personaCharacterId,
  };

  const locById = new Map(locations.map((l) => [l.id, l]));
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    [...edges],
    [...revealedEdgeIds]
  );

  const visibleEdges = unlockLore
    ? [...edges]
    : edges.filter((e) => isMovementEdgeRevealed(e, revealedIds, revealedPairs));

  let playerReachableIds: Set<string> | null = null;
  if (!unlockLore) {
    const startLocationId =
      locations.find((l) => l.is_starting_location)?.id ??
      locations[0]?.id ??
      activeLocationId;
    const effVisited =
      visitedLocationIds ??
      locations.filter((l) => l.is_visited).map((l) => l.id);
    playerReachableIds = computeNonSecretReachableLocationIds(
      [...locations],
      [...edges],
      {
        startLocationId,
        revealedEdgeIds: [...revealedEdgeIds],
        visitedLocationIds: [...effVisited],
        currentLocationId: activeLocationId,
      }
    );
  }

  const isLocationVisible = (locId: string | null | undefined): boolean => {
    if (!locId) return false;
    if (unlockLore) return true;
    return playerReachableIds ? playerReachableIds.has(locId) : false;
  };

  const partyByMemberId = buildPartyLookup(parties, povContext);
  const handledPartyTransitMemberIds = new Set<string>();
  const hiddenCharacterIds = new Set<string>();
  const visibleStationaryLocationByCharId: Record<string, string> = {};
  const stationaryByLocationId: Record<string, MapOccupantItem[]> = {};
  const visibleTransitUnits: MapTransitUnit[] = [];
  const visibleTransitByCharId: Record<string, MapTransitUnit> = {};
  const transitBucketsByPairKey: Record<string, MapTransitBucket> = {};

  const pushTransitUnit = (unit: MapTransitUnit) => {
    visibleTransitUnits.push(unit);
    for (const mid of unit.memberIds) visibleTransitByCharId[mid] = unit;
    addUnitToTransitBucket(transitBucketsByPairKey, unit.pairKey, unit);
  };

  // 1. Evaluate NPC party transit units
  for (const p of parties) {
    if (isControlledParty(p, povContext) || !p.movement_plan?.in_transit) continue;
    const rawMemberIds = filterOutControlledMemberIds(p.member_ids, povContext);
    const memberIds: string[] = [];
    for (const mid of rawMemberIds) {
      handledPartyTransitMemberIds.add(mid);
      const rec = characterRecords[mid];
      if (
        rec &&
        !isBundledCharacterVisibleOnMapOrElsewhere({
          char: rec,
          unlockLore,
          activeParties: parties,
          movementPlan: characterStates[mid]?.movement_plan ?? p.movement_plan,
          povContext,
        })
      ) {
        hiddenCharacterIds.add(mid);
      } else {
        memberIds.push(mid);
      }
    }
    if (memberIds.length === 0) continue;
    const unit = tryBuildVisibleTransitUnit({
      unitKind: "party",
      unitId: p.id,
      unitLabel: p.name || "NPC Party",
      memberIds,
      waypoints: p.movement_plan.waypoints,
      visibleEdges,
      allEdges: edges,
      unlockLore,
      isLocationVisible,
      characterRecords,
      locById,
    });
    if (!unit) {
      for (const mid of memberIds) hiddenCharacterIds.add(mid);
      continue;
    }
    pushTransitUnit(unit);
  }

  // 2. Evaluate character states (stationary & solo transit)
  const partiesArr = [...parties];
  for (const [cid, st] of Object.entries(characterStates)) {
    const rec = characterRecords[cid];
    if (
      isControlledActorId(cid, povContext) ||
      rec?.character_scope === "campaign_persona"
    ) {
      continue;
    }
    if (
      rec &&
      !isBundledCharacterVisibleOnMapOrElsewhere({
        char: rec,
        unlockLore,
        activeParties: parties,
        movementPlan: st.movement_plan ?? null,
        povContext,
      })
    ) {
      hiddenCharacterIds.add(cid);
      continue;
    }
    const charName = rec?.name || cid;
    const inTransit = isCharacterInTransit(cid, partiesArr, characterStates, povContext);

    if (inTransit) {
      if (handledPartyTransitMemberIds.has(cid)) continue;
      const unit = st.movement_plan
        ? tryBuildVisibleTransitUnit({
            unitKind: "solo",
            unitId: cid,
            unitLabel: charName,
            memberIds: [cid],
            waypoints: st.movement_plan.waypoints,
            visibleEdges,
            allEdges: edges,
            unlockLore,
            isLocationVisible,
            characterRecords,
            locById,
          })
        : null;
      if (!unit) {
        hiddenCharacterIds.add(cid);
        continue;
      }
      pushTransitUnit(unit);
      continue;
    }

    // Stationary character
    if (!isLocationVisible(st.current_location_id)) {
      hiddenCharacterIds.add(cid);
      continue;
    }
    const party = partyByMemberId.get(cid);
    visibleStationaryLocationByCharId[cid] = st.current_location_id;
    const bucket = stationaryByLocationId[st.current_location_id] ?? [];
    bucket.push({
      id: cid,
      name: charName,
      locationId: st.current_location_id,
      locationName: locById.get(st.current_location_id)?.name,
      partyId: party?.id ?? null,
      partyName: party?.name ?? null,
      inTransit: false,
    });
    stationaryByLocationId[st.current_location_id] = bucket;
  }

  return {
    playerReachableIds,
    visibleEdges,
    hiddenCharacterIds,
    visibleStationaryLocationByCharId,
    stationaryByLocationId,
    visibleTransitUnits,
    visibleTransitByCharId,
    transitBucketsByPairKey,
  };
}

export function resolveActiveCampaignCharacterStates(
  bundle: CampaignStateBundle,
  primaryCharacterId?: string
): Record<string, CharacterStateSnapshot> {
  const primaryId = primaryCharacterId ?? bundle.campaign.character_id;
  const activePovId = resolveActivePovActorId(bundle.campaign);
  const personaCharId = resolveCampaignPersonaActorId(bundle.campaign);
  const allStates = bundle.character_states ?? {};
  const withPrimary =
    !primaryId || allStates[primaryId] || !bundle.current_character_state
      ? allStates
      : { ...allStates, [primaryId]: bundle.current_character_state };
  const participantIds = bundle.campaign.participant_character_ids;
  const hasParticipantFilter = Boolean(participantIds && participantIds.length > 0);
  const allowed = new Set(participantIds ?? []);
  const filtered: Record<string, CharacterStateSnapshot> = {};
  for (const [cid, st] of Object.entries(withPrimary)) {
    const rec = bundle.character_records?.[cid];
    if (
      isControlledActorId(cid, bundle.campaign) ||
      (personaCharId && cid === personaCharId) ||
      (activePovId && cid === activePovId) ||
      rec?.character_scope === "campaign_persona"
    ) {
      continue;
    }
    if (!hasParticipantFilter || cid === primaryId || allowed.has(cid)) {
      filtered[cid] = st;
    }
  }
  return filtered;
}

export function computeBundleMapPresence(
  bundle: CampaignStateBundle,
  effectiveStates?: Record<string, CharacterStateSnapshot>,
  extraRecords?: Record<string, CharacterRecord>
): VisibleMapPresenceModel {
  const discovered = resolveBundleDiscoveredState(bundle);
  return computeVisibleMapPresence({
    locations: bundle.visible_locations ?? [],
    edges: bundle.visible_edges ?? [],
    parties: bundle.current_world_snapshot.parties ?? [],
    characterStates: effectiveStates ?? resolveActiveCampaignCharacterStates(bundle),
    characterRecords: { ...(extraRecords ?? {}), ...(bundle.character_records ?? {}) },
    activeLocationId: bundle.active_location.id,
    unlockLore: Boolean(bundle.campaign.world_settings?.unlock_lore),
    revealedEdgeIds: discovered.revealed_edge_ids,
    visitedLocationIds: discovered.visited_location_ids,
    activePovActorId: resolveActivePovActorId(bundle.campaign),
    personaCharacterId: resolveCampaignPersonaActorId(bundle.campaign),
  });
}

export function resolveCharacterMapVisibility(params: {
  characterId: string;
  currentLocationId: string;
  parties: readonly PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  presence: VisibleMapPresenceModel;
  locationNameById: ReadonlyMap<string, string>;
}): CharacterMapVisibilityResult {
  const {
    characterId,
    currentLocationId,
    parties,
    characterStates,
    presence,
    locationNameById,
  } = params;

  const isInTransit = isCharacterInTransit(
    characterId,
    [...parties],
    characterStates
  );

  if (presence.hiddenCharacterIds.has(characterId)) {
    return {
      isVisibleOnMap: false,
      isInTransit,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: null,
    };
  }

  if (isInTransit) {
    const unit = presence.visibleTransitByCharId[characterId];
    if (!unit) {
      return {
        isVisibleOnMap: false,
        isInTransit: true,
        safeElsewhereLocationName: undefined,
        mapFocusTarget: null,
      };
    }
    return {
      isVisibleOnMap: true,
      isInTransit: true,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: {
        kind: "transit",
        fromLocationId: unit.fromId,
        toLocationId: unit.toId,
        edgeId: unit.edgeId,
      },
    };
  }

  const locVisible =
    !presence.playerReachableIds ||
    presence.playerReachableIds.has(currentLocationId);
  if (!locVisible) {
    return {
      isVisibleOnMap: false,
      isInTransit: false,
      safeElsewhereLocationName: undefined,
      mapFocusTarget: null,
    };
  }

  return {
    isVisibleOnMap: true,
    isInTransit: false,
    safeElsewhereLocationName: locationNameById.get(currentLocationId),
    mapFocusTarget: { kind: "location", id: currentLocationId },
  };
}
