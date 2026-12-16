import {
  type CampaignStateBundle,
  type CharacterMapFocusTarget,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type MovementPlan,
  type PartyRecord,
  type PersonaRecord,
} from "../../types";
import {
  isControlledActorId,
  isControlledParty,
  resolveActivePovActorId,
  resolveBundleDiscoveredState,
  resolveCampaignPersonaActorId,
  type PovActorContext,
} from "../../utils/actorIdentity";
import { getActiveParties, getCharacterParty } from "../../utils/partyHelpers";
import {
  computeBundleMapPresence,
  resolveCharacterMapVisibility,
} from "../../utils/mapPresence";
import {
  isBundledCharacter,
  isBundledCharacterVisibleInCodex,
} from "../../utils/bundledCastVisibility";
import { evaluateClockPlanDisplay } from "../../utils/appointmentHelpers";
import {
  getCharacterEffectiveMovementPlan,
  type SchedulePillInfo,
} from "../../utils/movementHelpers";

export interface CodexCampaignCharacterEntry {
  record: CharacterRecord;
  state?: CharacterStateSnapshot;
  isPresent?: boolean;
  isInTransit?: boolean;
  elsewhereLocationName?: string;
  mapFocusTarget?: CharacterMapFocusTarget | null;
  isPrimary?: boolean;
  partyRole?: "player_party" | "npc_leader" | "npc_party" | null;
  partyName?: string | null;
  movementPlan?: MovementPlan | null;
  transitStatusLabel?: string | null;
  schedulePill?: SchedulePillInfo | null;
  routineScheduleSummary?: string | null;
  isMetOrPromoted?: boolean;
}

export interface CodexMajorCharacterItem {
  key: string;
  kind: "persona" | "character";
  id: string;
  title: string;
  matchTier: 0 | 1 | 2 | 3;
  group?: "persona" | "main" | "world_bundled";
  persona?: PersonaRecord;
  characterEntry?: CodexCampaignCharacterEntry;
}

function matchSimpleThreeTier(
  q: string,
  primary: readonly (string | null | undefined)[],
  tags: readonly (string | null | undefined)[],
  body: readonly (string | null | undefined)[]
): 1 | 2 | 3 | null {
  const norm = q.trim().toLowerCase();
  if (!norm) return null;
  for (const p of primary) {
    if ((p ?? "").toLowerCase().includes(norm)) return 1;
  }
  for (const t of tags) {
    if ((t ?? "").toLowerCase().includes(norm)) return 2;
  }
  for (const b of body) {
    if ((b ?? "").toLowerCase().includes(norm)) return 3;
  }
  return null;
}

function compareCastTitles(
  titleA: string,
  titleB: string,
  idA: string,
  idB: string
): number {
  const cmp = titleA.localeCompare(titleB, undefined, { sensitivity: "base" });
  if (cmp !== 0) return cmp;
  return idA.localeCompare(idB);
}

export function isCodexCharacterEntryVisible(
  entry: CodexCampaignCharacterEntry,
  options?: {
    unlockLore?: boolean;
    metCharacterIds?: ReadonlySet<string> | readonly string[];
    activeParties?: readonly PartyRecord[];
    povContext?: PovActorContext;
  }
): boolean {
  if (!isBundledCharacter(entry.record)) return true;
  if (options?.unlockLore) return true;
  if (options?.metCharacterIds !== undefined) {
    return isBundledCharacterVisibleInCodex({
      char: entry.record,
      unlockLore: Boolean(options.unlockLore),
      metCharacterIds: options.metCharacterIds,
      activeParties: options.activeParties,
      movementPlan: entry.movementPlan ?? entry.state?.movement_plan ?? null,
      povContext: options.povContext,
    });
  }
  if (entry.isMetOrPromoted !== undefined) {
    return entry.isMetOrPromoted;
  }
  return true;
}

export function buildCodexMajorCharacterList(
  activePersona: PersonaRecord | null | undefined,
  campaignCharacters: readonly CodexCampaignCharacterEntry[],
  query = "",
  options?: {
    unlockLore?: boolean;
    metCharacterIds?: ReadonlySet<string> | readonly string[];
    activeParties?: readonly PartyRecord[];
    povContext?: PovActorContext;
  }
): CodexMajorCharacterItem[] {
  const q = query.trim().toLowerCase();
  const items: CodexMajorCharacterItem[] = [];

  if (activePersona) {
    const tier = q
      ? matchSimpleThreeTier(
          q,
          [activePersona.name],
          activePersona.tags ?? [],
          [activePersona.tagline, activePersona.persona_bio, activePersona.species]
        )
      : null;
    if (!q || tier !== null) {
      items.push({
        key: `persona:${activePersona.id}`,
        kind: "persona",
        id: `persona:${activePersona.id}`,
        title: activePersona.name,
        matchTier: tier ?? 0,
        group: "persona",
        persona: activePersona,
      });
    }
  }

  const mainItems: CodexMajorCharacterItem[] = [];
  const bundledItems: CodexMajorCharacterItem[] = [];

  for (const entry of campaignCharacters) {
    if (!isCodexCharacterEntryVisible(entry, options)) continue;
    const rec = entry.record;
    const tier = q
      ? matchSimpleThreeTier(
          q,
          [rec.name],
          [...(rec.tags ?? []), ...(rec.communication_style ?? []), ...(rec.address_aliases ?? [])],
          [rec.tagline, rec.character_bio, rec.species]
        )
      : null;
    if (q && tier === null) continue;
    const isBundled = isBundledCharacter(rec);
    const item: CodexMajorCharacterItem = {
      key: `character:${rec.id}`,
      kind: "character",
      id: rec.id,
      title: rec.name,
      matchTier: tier ?? 0,
      group: isBundled ? "world_bundled" : "main",
      characterEntry: entry,
    };
    if (isBundled) bundledItems.push(item);
    else mainItems.push(item);
  }

  const sortGroup = (list: CodexMajorCharacterItem[]) =>
    list.sort((a, b) => {
      if (a.matchTier !== b.matchTier) return a.matchTier - b.matchTier;
      return compareCastTitles(a.title, b.title, a.id, b.id);
    });

  sortGroup(mainItems);
  sortGroup(bundledItems);

  return [...items, ...mainItems, ...bundledItems];
}

/** Resolve active campaign participant entries from CampaignStateBundle + catalog records. */
export function buildCampaignCharacterEntries(
  bundle: CampaignStateBundle,
  primaryCharacter: CharacterRecord | null,
  participants?: readonly CharacterRecord[],
  options?: {
    includeActivePovCharacter?: boolean;
  }
): CodexCampaignCharacterEntry[] {
  const byId = new Map<string, CharacterRecord>();
  for (const c of participants ?? []) byId.set(c.id, c);
  if (primaryCharacter) {
    byId.set(primaryCharacter.id, primaryCharacter);
  }

  const allStates = bundle.character_states ?? {};
  const effectiveStates =
    !primaryCharacter ||
    allStates[primaryCharacter.id] ||
    !bundle.current_character_state
      ? allStates
      : { ...allStates, [primaryCharacter.id]: bundle.current_character_state };
  const branchStateIds = Object.keys(effectiveStates);
  const participantIds = bundle.campaign.participant_character_ids;
  const primaryId = primaryCharacter?.id ?? bundle.campaign.character_id ?? null;
  const activePovId = resolveActivePovActorId(bundle.campaign);
  const personaCharId = resolveCampaignPersonaActorId(bundle.campaign);
  const ids =
    branchStateIds.length > 0
      ? participantIds?.length
        ? branchStateIds.filter(
            (id) => (primaryId && id === primaryId) || participantIds.includes(id)
          )
        : branchStateIds
      : participantIds?.length
        ? participantIds
        : primaryId
          ? [primaryId]
          : [];
  const isDirectCharacterStart =
    !bundle.campaign.persona_id && !bundle.campaign.persona_snapshot;
  const orderedIds = (primaryId
    ? [primaryId, ...ids.filter((id) => id !== primaryId)]
    : Array.from(new Set(ids))
  ).filter(
    (id) =>
      isDirectCharacterStart ||
      !isControlledActorId(id, bundle.campaign) ||
      Boolean(
        options?.includeActivePovCharacter &&
          activePovId &&
          id === activePovId &&
          (!personaCharId || id !== personaCharId)
      )
  );
  const hasExplicitPresentIds = bundle.present_character_ids !== undefined;
  const presentIds = new Set(bundle.present_character_ids ?? []);
  const locNames = new Map(
    bundle.visible_locations.map((l) => [l.id, l.name])
  );
  const activeLocId = bundle.active_location.id;
  const activeParties = getActiveParties(bundle);
  const discovered = resolveBundleDiscoveredState(bundle);
  const metCharacterIds = new Set(discovered.met_character_ids);

  const locNameRecord = Object.fromEntries(locNames);
  const presence = computeBundleMapPresence(bundle, effectiveStates, Object.fromEntries(byId));
  const playerReachableIds = presence.playerReachableIds ?? undefined;

  return orderedIds.flatMap((id) => {
    const record = bundle.character_records?.[id] ?? byId.get(id);
    const state =
      effectiveStates[id] ??
      (primaryCharacter && id === primaryCharacter.id
        ? bundle.current_character_state ?? undefined
        : undefined);
    if (!record || !state) return [];
    const vis = resolveCharacterMapVisibility({
      characterId: record.id,
      currentLocationId: state.current_location_id,
      parties: activeParties,
      characterStates: effectiveStates,
      presence,
      locationNameById: locNames,
      povContext: bundle.campaign,
    });
    const isPresent = hasExplicitPresentIds
      ? presentIds.has(id) && !vis.isInTransit
      : state.current_location_id === activeLocId && !vis.isInTransit;
    const cParty = getCharacterParty(activeParties, record.id);
    const movementPlan = getCharacterEffectiveMovementPlan(
      record.id,
      activeParties,
      effectiveStates,
      bundle.campaign
    );
    const worldTs = bundle.current_world_snapshot.world_timestamp;
    const clockEval = movementPlan
      ? evaluateClockPlanDisplay({
          plan: movementPlan,
          currentLocationId: state.current_location_id,
          worldTimestamp: worldTs,
          edges: bundle.visible_edges ?? [],
          locNameById: locNameRecord,
          allowedLocationIds: playerReachableIds,
        })
      : null;
    const transitStatusLabel = clockEval?.statusLabel ?? null;
    const schedulePill = isPresent ? clockEval?.herePill ?? null : null;
    const routineScheduleSummary = clockEval?.codexSummary ?? null;
    const partyRole = cParty
      ? isControlledParty(cParty, bundle.campaign)
        ? "player_party"
        : cParty.leader_id === record.id
        ? "npc_leader"
        : "npc_party"
      : null;
    const isMetOrPromoted =
      Boolean(activePovId && record.id === activePovId) ||
      isPresent ||
      isBundledCharacterVisibleInCodex({
        char: record,
        unlockLore: false,
        metCharacterIds,
        activeParties,
        movementPlan,
        povContext: bundle.campaign,
      });
    return [
      {
        record,
        state,
        isPresent,
        isInTransit: vis.isInTransit,
        elsewhereLocationName: vis.safeElsewhereLocationName,
        mapFocusTarget: vis.mapFocusTarget,
        isPrimary: Boolean(primaryCharacter && record.id === primaryCharacter.id),
        partyRole,
        partyName: cParty?.name ?? null,
        movementPlan,
        transitStatusLabel,
        schedulePill,
        routineScheduleSummary,
        isMetOrPromoted,
      },
    ];
  });
}
