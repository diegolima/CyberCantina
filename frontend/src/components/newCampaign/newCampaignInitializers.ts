import type {
  CharacterRecord,
  CreateCampaignPayload,
  LocationNode,
  NarrativeVoice,
  PersonaRecord,
  WorldRecord,
} from "../../types";
import {
  buildSoloAllowedRoutineLocIds,
  resolveEffectiveSoloRoutine,
} from "./step3RoutineHelpers";
import {
  resolveCharacterEffectiveLocations,
  sanitizeDraftNpcParties,
  toCharacterRoutinesPayload,
  toStartingNpcPartyPayload,
  type DraftStartingNpcParty,
  type DraftStartingRoutine,
} from "../newCampaignHelpers";

export type CampaignWizardStep = 1 | 2 | 3 | 4;
export type ProtagonistStartMode = "persona" | "character";

export function mergeEligibleProtagonistCast(
  libraryCharacters: readonly CharacterRecord[],
  worldCastCharacters: readonly CharacterRecord[]
): CharacterRecord[] {
  const byId = new Map<string, CharacterRecord>();
  for (const c of worldCastCharacters) {
    if (!c.pending_deletion) byId.set(c.id, c);
  }
  for (const c of libraryCharacters) {
    if (!c.pending_deletion) byId.set(c.id, c);
  }
  return Array.from(byId.values());
}

export const CAMPAIGN_PREFIXES: readonly string[] = [
  "Chronicles of",
  "Adventures in",
  "Tales from",
  "Shadows of",
  "Echoes of",
  "Journey through",
  "Legends of",
  "Secrets of",
  "The Fall of",
  "Whispers of",
] as const;

export function clampRoutineSpeed(raw: string): number {
  const parsed = Number(raw);
  if (!Number.isFinite(parsed) || parsed <= 0) return 1.0;
  return Math.max(0.25, Math.min(10, parsed));
}

let fallbackPrefixIndex = 0;

/**
 * Selects a campaign title prefix using Web Crypto when available, or deterministic rotation otherwise.
 */
export function getRandomPrefix(): string {
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.getRandomValues === "function"
  ) {
    const buf = new Uint32Array(1);
    crypto.getRandomValues(buf);
    return CAMPAIGN_PREFIXES[buf[0] % CAMPAIGN_PREFIXES.length];
  }
  const idx = fallbackPrefixIndex;
  fallbackPrefixIndex = (fallbackPrefixIndex + 1) % CAMPAIGN_PREFIXES.length;
  return CAMPAIGN_PREFIXES[idx];
}

export function resolveInitialWorldId(
  worlds: readonly WorldRecord[],
  initialWorldId?: string
): string {
  const selectable = worlds.filter((w) => !w.pending_deletion);
  if (initialWorldId && selectable.some((w) => w.id === initialWorldId)) {
    return initialWorldId;
  }
  return selectable[0]?.id ?? "";
}

export function resolveInitialPersonaId(
  personas: readonly PersonaRecord[],
  initialPersonaId?: string
): string {
  if (initialPersonaId && personas.some((p) => p.id === initialPersonaId)) {
    return initialPersonaId;
  }
  return personas[0]?.id ?? "";
}

export function resolveInitialCharacterIds(
  characters: readonly CharacterRecord[],
  initialCharacterId?: string
): string[] {
  const selectable = characters.filter((c) => !c.pending_deletion);
  if (initialCharacterId && selectable.some((c) => c.id === initialCharacterId)) {
    return [initialCharacterId];
  }
  return selectable.length > 0 ? [selectable[0].id] : [];
}

export function resolveDefaultNarrativeVoice(
  charCount: number,
  startFocus: "world" | "character"
): NarrativeVoice {
  return charCount === 1 && startFocus === "character"
    ? "first_person"
    : "storyteller";
}

export function omitRecordKey<T>(
  prev: Record<string, T>,
  key: string
): Record<string, T> {
  if (!(key in prev)) return prev;
  const copy = { ...prev };
  delete copy[key];
  return copy;
}

export function buildCreateCampaignPayload(params: {
  worldId: string;
  worldName: string;
  selectedWorld?: WorldRecord | null;
  activePrefix: string;
  campaignName: string;
  selectableCharacters: readonly CharacterRecord[];
  extraCastCharacters?: readonly CharacterRecord[];
  selectedCharIds: readonly string[];
  startInPartyIds: readonly string[];
  draftNpcParties: readonly DraftStartingNpcParty[];
  availableSpawnLocations: readonly LocationNode[];
  nonSecretReachableIds?: ReadonlySet<string>;
  startLocId: string;
  charLocationMap: Record<string, string>;
  charRoutines: Record<string, DraftStartingRoutine | null>;
  startFocus: "world" | "character";
  focusCharId: string;
  selectedPersonaId?: string;
  protagonistMode?: ProtagonistStartMode;
  initialPovCharacterId?: string | null;
  canConfigureStartingRoutines: boolean;
  effectiveNarrativeVoice: NarrativeVoice;
  includeWorldCast?: boolean;
}): CreateCampaignPayload | { error: string } {
  const {
    worldId,
    worldName,
    selectedWorld,
    activePrefix,
    campaignName,
    selectableCharacters,
    extraCastCharacters = [],
    selectedCharIds,
    startInPartyIds,
    draftNpcParties,
    availableSpawnLocations,
    nonSecretReachableIds,
    startLocId,
    charLocationMap,
    charRoutines,
    startFocus,
    focusCharId,
    selectedPersonaId,
    protagonistMode = "persona",
    initialPovCharacterId,
    canConfigureStartingRoutines,
    effectiveNarrativeVoice,
    includeWorldCast = true,
  } = params;

  if (!worldId) return { error: "Please select a world." };
  const allCastPool = mergeEligibleProtagonistCast(
    selectableCharacters,
    extraCastCharacters
  );
  const cleanInitialPov =
    protagonistMode === "character"
      ? (initialPovCharacterId ?? "").trim() || null
      : null;
  if (
    protagonistMode === "character" &&
    (!cleanInitialPov || !allCastPool.some((c) => c.id === cleanInitialPov))
  ) {
    return { error: "Please select a cast character to start as." };
  }

  const effectiveCharIds = selectedCharIds.filter((cid) =>
    allCastPool.some((c) => c.id === cid)
  );
  if (cleanInitialPov && !effectiveCharIds.includes(cleanInitialPov)) {
    effectiveCharIds.unshift(cleanInitialPov);
  }
  const bundledCastCount = selectedWorld?.bundled_cast_count ?? 0;
  const usesWorldCast = Boolean(includeWorldCast && bundledCastCount > 0);
  if (effectiveCharIds.length === 0 && !usesWorldCast) {
    return { error: "Please select at least one character in Step 2." };
  }

  const finalName = campaignName.trim() || `${activePrefix} ${worldName}`;
  const effectiveStartInPartyIds = startInPartyIds.filter(
    (cid) => effectiveCharIds.includes(cid) && cid !== cleanInitialPov
  );
  const excludedNpcIds = new Set(effectiveStartInPartyIds);
  if (cleanInitialPov) excludedNpcIds.add(cleanInitialPov);
  const sanitizedNpcParties = sanitizeDraftNpcParties({
    draftNpcParties: [...draftNpcParties],
    validCharIds: new Set(effectiveCharIds),
    excludedCharIds: excludedNpcIds,
    allowedLocIds: new Set(availableSpawnLocations.map((l) => l.id)),
    fallbackLocId: startLocId,
  });
  const effectiveLocationsPayload = resolveCharacterEffectiveLocations({
    selectedCharIds: effectiveCharIds,
    startLocId,
    startInPartyIds: effectiveStartInPartyIds,
    draftNpcParties: sanitizedNpcParties,
    charLocationMap,
    selectedCharacters: allCastPool,
    selectedWorld,
  });
  const effectivePlayerStartLocId = cleanInitialPov
    ? effectiveLocationsPayload[cleanInitialPov] || startLocId
    : startLocId;
  const otherCharIds = cleanInitialPov
    ? effectiveCharIds.filter((cid) => cid !== cleanInitialPov)
    : effectiveCharIds;
  const coLocatedIds = new Set(
    otherCharIds.filter(
      (cid) => (effectiveLocationsPayload[cid] || startLocId) === effectivePlayerStartLocId
    )
  );
  const effectiveFocus: "world" | "character" =
    otherCharIds.length > 0 && startFocus === "character" && coLocatedIds.size > 0
      ? "character"
      : "world";
  const effectiveFocusCharId =
    effectiveFocus === "character" && coLocatedIds.has(focusCharId)
      ? focusCharId
      : effectiveFocus === "character"
        ? otherCharIds.find((cid) => coLocatedIds.has(cid)) ??
          otherCharIds[0] ??
          effectiveCharIds[0]
        : otherCharIds[0] ?? effectiveCharIds[0];

  const allowedSpawnLocIds = new Set(availableSpawnLocations.map((l) => l.id));
  const routinePoolIds = nonSecretReachableIds ?? allowedSpawnLocIds;
  const claimedPartyMembers = new Set<string>(effectiveStartInPartyIds);
  if (cleanInitialPov) claimedPartyMembers.add(cleanInitialPov);
  for (const p of sanitizedNpcParties) {
    for (const mid of p.member_ids) claimedPartyMembers.add(mid);
  }
  const soloParticipantIds = new Set(
    effectiveCharIds.filter((cid) => !claimedPartyMembers.has(cid))
  );
  const selectedCharRecords = allCastPool.filter((c) =>
    effectiveCharIds.includes(c.id)
  );
  const resolvedSoloRoutines: Record<string, DraftStartingRoutine> = {};
  for (const ch of selectedCharRecords) {
    if (!soloParticipantIds.has(ch.id)) continue;
    const eff = resolveEffectiveSoloRoutine(
      ch,
      selectedWorld,
      canConfigureStartingRoutines,
      charRoutines[ch.id]
    );
    if (eff) resolvedSoloRoutines[ch.id] = eff;
  }
  const allowedLocIdsByChar = buildSoloAllowedRoutineLocIds(
    selectedCharRecords,
    selectedWorld,
    routinePoolIds
  );
  const characterRoutinesPayload = toCharacterRoutinesPayload({
    charRoutines: resolvedSoloRoutines,
    soloCharIds: soloParticipantIds,
    allowedLocIds: routinePoolIds,
    allowedLocIdsByChar,
    routinesSupported: canConfigureStartingRoutines,
  });

  return {
    name: finalName,
    world_id: worldId,
    character_id: effectiveFocusCharId,
    character_ids: effectiveCharIds,
    start_focus: effectiveFocus,
    focus_character_id: effectiveFocusCharId,
    persona_id: cleanInitialPov ? null : selectedPersonaId,
    ...(cleanInitialPov ? { initial_pov_character_id: cleanInitialPov } : {}),
    character_locations: effectiveLocationsPayload,
    start_in_party_character_ids: effectiveStartInPartyIds,
    starting_npc_parties: toStartingNpcPartyPayload(
      sanitizedNpcParties,
      routinePoolIds,
      canConfigureStartingRoutines
    ),
    character_routines: characterRoutinesPayload,
    narrative_voice: effectiveNarrativeVoice,
    include_world_cast: Boolean(includeWorldCast),
  };
}
