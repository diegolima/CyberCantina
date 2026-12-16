import {
  USER_PARTY_MEMBER_ID,
  type ActorDisclosureProvenance,
  type AppointmentAttendee,
  type CampaignRecord,
  type CampaignStateBundle,
  type CharacterDiscoveredState,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type ItemInstance,
  type MovementLinkOverride,
  type PartyRecord,
  type PersonaItemInstance,
  type PersonaLoreEntry,
  type PersonaTurnStateSnapshot,
  type TurnNodeRecord,
  type WorldStateSnapshot,
} from "../types";

export const LEGACY_PLAYER_SENTINELS = new Set<string>(["player", USER_PARTY_MEMBER_ID]);

export type PovActorContext =
  | Pick<CampaignRecord, "active_pov_actor_id" | "persona_character_id">
  | string
  | null
  | undefined;

/** Return true if `actorId` is a legacy player sentinel ('player' or 'user'). */
export function isLegacyPlayerSentinel(actorId: string | null | undefined): boolean {
  if (typeof actorId !== "string") return false;
  return LEGACY_PLAYER_SENTINELS.has(actorId.trim().toLowerCase());
}

/** Resolve the campaign's materialized persona actor ID, if present. */
export function resolveCampaignPersonaActorId(
  campaign?: Pick<CampaignRecord, "persona_character_id"> | null
): string | null {
  const clean = campaign?.persona_character_id?.trim();
  return clean || null;
}

/** Resolve the campaign's active POV actor ID (falling back to persona_character_id). */
export function resolveActivePovActorId(
  campaign?: Pick<CampaignRecord, "active_pov_actor_id" | "persona_character_id"> | null
): string | null {
  const active = campaign?.active_pov_actor_id?.trim();
  if (active) return active;
  return resolveCampaignPersonaActorId(campaign);
}

/** Translate legacy 'player'/'user' sentinels into `personaCharacterId` when available. */
export function resolveLegacyActorId(
  actorId: string | null | undefined,
  personaCharacterId?: string | null
): string | null {
  if (typeof actorId !== "string") return null;
  const clean = actorId.trim();
  if (!clean) return null;
  const cleanPersona = personaCharacterId?.trim() || "";
  if (isLegacyPlayerSentinel(clean)) {
    return cleanPersona || clean;
  }
  return clean;
}

function extractPovIdPair(ctx?: PovActorContext): {
  activePovId: string | null;
  personaCharId: string | null;
} {
  if (!ctx) return { activePovId: null, personaCharId: null };
  if (typeof ctx === "string") {
    const clean = ctx.trim() || null;
    return { activePovId: clean, personaCharId: null };
  }
  return {
    activePovId: resolveActivePovActorId(ctx),
    personaCharId: resolveCampaignPersonaActorId(ctx),
  };
}

/** Return true if `actorId` refers to the user-controlled protagonist or a legacy sentinel. */
export function isControlledActorId(
  actorId: string | null | undefined,
  ctx?: PovActorContext
): boolean {
  if (typeof actorId !== "string") return false;
  const clean = actorId.trim();
  if (!clean) return false;
  if (isLegacyPlayerSentinel(clean)) return true;
  const { activePovId, personaCharId } = extractPovIdPair(ctx);
  if (activePovId && clean === activePovId) return true;
  if (personaCharId && !activePovId && clean === personaCharId) return true;
  return false;
}

/** Return true when `party` contains the active POV actor or a legacy player sentinel. */
export function isControlledParty(
  party: Pick<PartyRecord, "member_ids"> | null | undefined,
  ctx?: PovActorContext
): boolean {
  if (!party?.member_ids?.length) return false;
  return party.member_ids.some((mid) => isControlledActorId(mid, ctx));
}

/** Filter out controlled protagonist IDs and legacy sentinels from a member list. */
export function filterOutControlledMemberIds(
  memberIds: readonly string[],
  ctx?: PovActorContext
): string[] {
  return memberIds.filter((mid) => !isControlledActorId(mid, ctx));
}

/** Return true when an appointment attendee targets the user-controlled protagonist. */
export function isAppointmentAttendeeControlled(
  att: Pick<AppointmentAttendee, "kind" | "id">,
  ctx?: PovActorContext
): boolean {
  if (att.kind === "player") return true;
  return att.kind === "character" && isControlledActorId(att.id, ctx);
}

/** Return true when `ds` contains at least one discovered ID across any ledger bucket. */
export function hasPopulatedDiscoveredState(
  ds: Partial<CharacterDiscoveredState> | null | undefined
): boolean {
  if (!ds) return false;
  return Boolean(
    (ds.visited_location_ids?.length ?? 0) > 0 ||
      (ds.visited_container_ids?.length ?? 0) > 0 ||
      (ds.revealed_lore_ids?.length ?? 0) > 0 ||
      (ds.revealed_edge_ids?.length ?? 0) > 0 ||
      (ds.revealed_prop_ids?.length ?? 0) > 0 ||
      (ds.met_character_ids?.length ?? 0) > 0
  );
}

/** Resolve discovery state for the active POV actor, with legacy WorldStateSnapshot fallback. */
export function resolveActorDiscoveredState(params: {
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>> | null;
  activePovActorId?: string | null;
  worldSnapshot?: Pick<
    WorldStateSnapshot,
    | "visited_location_ids"
    | "visited_container_ids"
    | "revealed_lore_ids"
    | "revealed_edge_ids"
    | "revealed_prop_ids"
    | "met_character_ids"
  > | null;
}): CharacterDiscoveredState {
  const { characterStates, activePovActorId, worldSnapshot } = params;
  const povDs = activePovActorId
    ? characterStates?.[activePovActorId]?.discovered_state
    : undefined;
  if (povDs && hasPopulatedDiscoveredState(povDs)) {
    return {
      visited_location_ids: povDs.visited_location_ids ?? [],
      visited_container_ids: povDs.visited_container_ids ?? [],
      revealed_lore_ids: povDs.revealed_lore_ids ?? [],
      revealed_edge_ids: povDs.revealed_edge_ids ?? [],
      revealed_prop_ids: povDs.revealed_prop_ids ?? [],
      met_character_ids: povDs.met_character_ids ?? [],
    };
  }
  return {
    visited_location_ids: worldSnapshot?.visited_location_ids ?? [],
    visited_container_ids: worldSnapshot?.visited_container_ids ?? [],
    revealed_lore_ids: worldSnapshot?.revealed_lore_ids ?? [],
    revealed_edge_ids: worldSnapshot?.revealed_edge_ids ?? [],
    revealed_prop_ids: worldSnapshot?.revealed_prop_ids ?? [],
    met_character_ids: worldSnapshot?.met_character_ids ?? [],
  };
}

/** Resolve active-POV discovery state from a CampaignStateBundle. */
export function resolveBundleDiscoveredState(
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "character_states" | "current_world_snapshot"
  >
): CharacterDiscoveredState {
  return resolveActorDiscoveredState({
    characterStates: bundle.character_states,
    activePovActorId: resolveActivePovActorId(bundle.campaign),
    worldSnapshot: bundle.current_world_snapshot,
  });
}

/** Resolve POV-scoped discovery state for a historical turn node, with bundle/snapshot fallback. */
export function resolveTurnDiscoveredState(
  turn: Pick<TurnNodeRecord, "pov_actor_id" | "character_states" | "world_snapshot"> | null | undefined,
  bundle: Pick<
    CampaignStateBundle,
    "campaign" | "character_states" | "current_world_snapshot"
  >
): CharacterDiscoveredState {
  const turnPovId =
    turn?.pov_actor_id?.trim() || resolveActivePovActorId(bundle.campaign);
  const turnPovDs = turnPovId
    ? turn?.character_states?.[turnPovId]?.discovered_state
    : undefined;
  if (turnPovDs && hasPopulatedDiscoveredState(turnPovDs)) {
    return {
      visited_location_ids: turnPovDs.visited_location_ids ?? [],
      visited_container_ids: turnPovDs.visited_container_ids ?? [],
      revealed_lore_ids: turnPovDs.revealed_lore_ids ?? [],
      revealed_edge_ids: turnPovDs.revealed_edge_ids ?? [],
      revealed_prop_ids: turnPovDs.revealed_prop_ids ?? [],
      met_character_ids: turnPovDs.met_character_ids ?? [],
    };
  }
  if (turn?.world_snapshot) {
    return resolveActorDiscoveredState({
      characterStates: bundle.character_states,
      activePovActorId: turnPovId,
      worldSnapshot: turn.world_snapshot,
    });
  }
  return resolveBundleDiscoveredState(bundle);
}

/** Resolve standing bypass_blocked_links for the active POV with legacy personaTurnState fallback. */
export function resolveActorBypassBlockedLinks(params: {
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>> | null;
  activePovActorId?: string | null;
  personaTurnState?: PersonaTurnStateSnapshot | null;
}): MovementLinkOverride[] {
  const { characterStates, activePovActorId, personaTurnState } = params;
  const actorBypass = activePovActorId
    ? characterStates?.[activePovActorId]?.bypass_blocked_links
    : undefined;
  if (actorBypass && actorBypass.length > 0) {
    return actorBypass;
  }
  return personaTurnState?.player_bypass_blocked_links ?? [];
}

export interface ResolvedSubjectDisclosures {
  subjectActorId: string;
  keys: string[];
  provenanceByKey: Record<string, ActorDisclosureProvenance>;
}

/** Resolve the secret keys + provenance an observer knows about `subjectActorId`. */
export function resolveActorDisclosuresForSubject(params: {
  observerState: Pick<
    CharacterStateSnapshot,
    | "actor_disclosures"
    | "actor_disclosure_provenance"
    | "unlocked_persona_keys"
    | "persona_knowledge_provenance"
  >;
  subjectActorId?: string | null;
  personaCharacterId?: string | null;
}): ResolvedSubjectDisclosures {
  const { observerState, subjectActorId, personaCharacterId } = params;
  const cleanPersonaId = personaCharacterId?.trim() || null;
  const cleanSubjectId = subjectActorId?.trim() || cleanPersonaId || "player";
  const isPersonaOrLegacySubject =
    !subjectActorId?.trim() ||
    isLegacyPlayerSentinel(cleanSubjectId) ||
    (cleanPersonaId !== null && cleanSubjectId === cleanPersonaId);

  const keys: string[] = [];
  const seen = new Set<string>();
  const addKey = (raw: string | null | undefined) => {
    const clean = (raw ?? "").trim();
    if (clean && !seen.has(clean)) {
      seen.add(clean);
      keys.push(clean);
    }
  };

  const disclosures = observerState.actor_disclosures ?? {};
  for (const k of disclosures[cleanSubjectId] ?? []) addKey(k);
  if (isPersonaOrLegacySubject) {
    if (cleanPersonaId) {
      for (const k of disclosures[cleanPersonaId] ?? []) addKey(k);
    }
    for (const sentinel of LEGACY_PLAYER_SENTINELS) {
      for (const k of disclosures[sentinel] ?? []) addKey(k);
    }
    for (const k of observerState.unlocked_persona_keys ?? []) addKey(k);
  }

  const provMap = observerState.actor_disclosure_provenance ?? {};
  const legacyProvMap = observerState.persona_knowledge_provenance ?? {};
  const provenanceByKey: Record<string, ActorDisclosureProvenance> = {};
  for (const k of keys) {
    let prov: ActorDisclosureProvenance | undefined =
      provMap[`${cleanSubjectId}:${k}`];
    if (!prov && isPersonaOrLegacySubject) {
      if (cleanPersonaId) prov = provMap[`${cleanPersonaId}:${k}`];
      if (!prov) prov = provMap[`player:${k}`] ?? provMap[`user:${k}`];
      if (!prov) prov = provMap[k] ?? legacyProvMap[k];
    } else if (!prov) {
      prov = provMap[k];
    }
    if (prov) {
      provenanceByKey[k] = prov;
    }
  }

  return { subjectActorId: cleanSubjectId, keys, provenanceByKey };
}

/** Collect pairwise disclosures for other cast subjects visible to the current viewer. */
export function resolveVisibleSecondaryDisclosures(params: {
  observerState: Pick<
    CharacterStateSnapshot,
    "actor_disclosures" | "actor_disclosure_provenance"
  >;
  primarySubjectId: string;
  personaCharacterId?: string | null;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
  unlockLore: boolean;
}): ResolvedSubjectDisclosures[] {
  const {
    observerState,
    primarySubjectId,
    personaCharacterId,
    activePovDisclosures,
    unlockLore,
  } = params;
  const disclosures = observerState.actor_disclosures ?? {};
  const cleanPersonaId = personaCharacterId?.trim() || null;
  const isPrimaryLegacyPersona =
    isLegacyPlayerSentinel(primarySubjectId) ||
    (cleanPersonaId !== null && primarySubjectId === cleanPersonaId);

  const out: ResolvedSubjectDisclosures[] = [];
  for (const [rawSubjectId, rawKeys] of Object.entries(disclosures)) {
    const subjectId = rawSubjectId.trim();
    if (!subjectId || subjectId === primarySubjectId) continue;
    if (
      isPrimaryLegacyPersona &&
      (isLegacyPlayerSentinel(subjectId) ||
        (cleanPersonaId !== null && subjectId === cleanPersonaId))
    ) {
      continue;
    }
    const resolved = resolveActorDisclosuresForSubject({
      observerState,
      subjectActorId: subjectId,
      personaCharacterId,
    });
    const visibleKeys = unlockLore
      ? resolved.keys
      : (rawKeys ?? []).filter((k) =>
          Boolean(activePovDisclosures?.[subjectId]?.includes(k))
        );
    if (visibleKeys.length === 0) continue;
    const filteredProv: Record<string, ActorDisclosureProvenance> = {};
    for (const k of visibleKeys) {
      if (resolved.provenanceByKey[k]) {
        filteredProv[k] = resolved.provenanceByKey[k];
      }
    }
    out.push({
      subjectActorId: subjectId,
      keys: visibleKeys,
      provenanceByKey: filteredProv,
    });
  }
  return out;
}

/** True if a character/persona item is visible to the current POV viewer (or GM Mode). */
export function isSecretItemVisibleToViewer(params: {
  item: Pick<ItemInstance | PersonaItemInstance, "id" | "is_secret">;
  subjectId: string;
  activePovActorId?: string | null;
  unlockLore?: boolean;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
}): boolean {
  const { item, subjectId, activePovActorId, unlockLore = false, activePovDisclosures } = params;
  if (!item.is_secret) return true;
  if (unlockLore) return true;
  if (activePovActorId && subjectId === activePovActorId) return true;
  return Boolean(activePovDisclosures?.[subjectId]?.includes(item.id));
}

/** True if a character's age badge is visible to the current POV viewer (or GM Mode). */
export function isCharacterAgeVisibleToViewer(params: {
  character: Pick<CharacterRecord, "id" | "age_is_secret">;
  activePovActorId?: string | null;
  unlockLore?: boolean;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
}): boolean {
  const { character, activePovActorId, unlockLore = false, activePovDisclosures } = params;
  if (!character.age_is_secret) return true;
  if (unlockLore) return true;
  if (activePovActorId && character.id === activePovActorId) return true;
  return Boolean(activePovDisclosures?.[character.id]?.includes("age"));
}

/** True if a character's lore entry is visible to the current POV viewer (or GM Mode). */
export function isCharacterLoreEntryVisibleToViewer(params: {
  entry: Pick<PersonaLoreEntry, "id" | "is_secret">;
  subjectId: string;
  activePovActorId?: string | null;
  unlockLore?: boolean;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
}): boolean {
  const { entry, subjectId, activePovActorId, unlockLore = false, activePovDisclosures } = params;
  if (!entry.is_secret) return true;
  if (unlockLore) return true;
  if (activePovActorId && subjectId === activePovActorId) return true;
  return Boolean(activePovDisclosures?.[subjectId]?.includes(entry.id));
}

/** Resolve the active POV actor's display name (character record when cast POV or persona-free, else persona snapshot). */
export function resolveActivePovDisplayName(
  bundle: Pick<CampaignStateBundle, "campaign" | "character_records">,
  fallback = "Protagonist"
): string {
  const activePovId = resolveActivePovActorId(bundle.campaign);
  const personaCharId = resolveCampaignPersonaActorId(bundle.campaign);
  const personaName = bundle.campaign.persona_snapshot?.name?.trim();
  if (activePovId && (!personaCharId || activePovId !== personaCharId)) {
    const charName = bundle.character_records?.[activePovId]?.name?.trim();
    if (charName) return charName;
  }
  if (personaName) return personaName;
  if (activePovId) {
    const charName = bundle.character_records?.[activePovId]?.name?.trim();
    if (charName) return charName;
  }
  return fallback;
}

/** Resolve the active POV actor's portrait URL (character portrait when cast POV or persona-free, else persona portrait). */
export function resolveActivePovPortraitUrl(
  bundle: Pick<CampaignStateBundle, "campaign" | "character_records">
): string | null {
  const activePovId = resolveActivePovActorId(bundle.campaign);
  const personaCharId = resolveCampaignPersonaActorId(bundle.campaign);
  if (activePovId && (!personaCharId || activePovId !== personaCharId)) {
    const charRec = bundle.character_records?.[activePovId];
    const charPortrait =
      charRec?.portraits?.default ||
      Object.values(charRec?.portraits ?? {}).find((u) => Boolean(u)) ||
      null;
    if (charPortrait) return charPortrait;
  }
  if (bundle.campaign.persona_snapshot?.portrait_url) {
    return bundle.campaign.persona_snapshot.portrait_url;
  }
  if (activePovId) {
    const charRec = bundle.character_records?.[activePovId];
    return (
      charRec?.portraits?.default ||
      Object.values(charRec?.portraits ?? {}).find((u) => Boolean(u)) ||
      null
    );
  }
  return null;
}

/** Resolve the active POV CharacterRecord when starting directly as a cast Character or switched POV. */
export function resolveActivePovCharacterRecord(
  bundle: Pick<CampaignStateBundle, "campaign" | "character_records">
): CharacterRecord | null {
  const activePovId = resolveActivePovActorId(bundle.campaign);
  if (!activePovId) return null;
  return bundle.character_records?.[activePovId] ?? null;
}
