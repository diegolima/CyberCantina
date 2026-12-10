import type { CharacterRecord, WorldRecord } from "../types";

export const STANDALONE_WORLD_FILTER = "__standalone__" as const;

export type CharacterWorldFilterValue = string;

export interface CharacterWorldFilterOptionItem {
  id: string;
  name: string;
  count: number;
}

export interface CharacterWorldFilterOptions {
  hasAnyWorldAssociation: boolean;
  worlds: CharacterWorldFilterOptionItem[];
  standaloneCount: number;
}

export interface FilterCharactersWithWorldParams {
  query: string;
  worldFilter: CharacterWorldFilterValue;
  includeTagline?: boolean;
}

/**
 * Normalize a world name into a Unicode-safe hyphenated slug for forgiving search matching.
 * Preserves non-ASCII letters/digits while trimming, lowercasing, and collapsing whitespace
 * and repeated hyphens into a single `-`.
 */
export function normalizeWorldSearchSlug(name: string): string {
  let slug = name
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-");
  if (slug.startsWith("-")) slug = slug.slice(1);
  if (slug.endsWith("-")) slug = slug.slice(0, -1);
  return slug;
}

/**
 * Build a lookup map of world IDs to WorldRecord instances.
 */
export function buildWorldMap(
  worlds: readonly WorldRecord[]
): Map<string, WorldRecord> {
  const map = new Map<string, WorldRecord>();
  for (const world of worlds) {
    map.set(world.id, world);
  }
  return map;
}

/**
 * Compute world filter dropdown options from the given characters and active world map.
 * Excludes worlds with 0 characters in the list; puts `preferredWorldId` first when present,
 * then sorts remaining worlds case-insensitively by name (tie-breaking by ID).
 */
export function buildCharacterWorldFilterOptions(
  characters: readonly CharacterRecord[],
  worldMap: ReadonlyMap<string, WorldRecord>,
  preferredWorldId?: string
): CharacterWorldFilterOptions {
  const counts = new Map<string, number>();
  let standaloneCount = 0;

  for (const char of characters) {
    const wid = char.world_id;
    if (wid && worldMap.has(wid)) {
      counts.set(wid, (counts.get(wid) ?? 0) + 1);
    } else {
      standaloneCount += 1;
    }
  }

  const worlds: CharacterWorldFilterOptionItem[] = [];
  for (const [id, count] of counts.entries()) {
    const world = worldMap.get(id);
    if (!world) continue;
    worlds.push({ id, name: world.name, count });
  }

  worlds.sort((a, b) => {
    if (preferredWorldId) {
      const aPref = a.id === preferredWorldId;
      const bPref = b.id === preferredWorldId;
      if (aPref !== bPref) return aPref ? -1 : 1;
    }
    const nameCmp = a.name.localeCompare(b.name, undefined, {
      sensitivity: "base",
    });
    if (nameCmp !== 0) return nameCmp;
    return a.id.localeCompare(b.id);
  });

  return {
    hasAnyWorldAssociation: worlds.length > 0,
    worlds,
    standaloneCount,
  };
}

/**
 * Synchronously resolve a valid world filter value against current options so stale
 * or deleted world IDs (or Standalone when none exist) degrade immediately to "".
 */
export function resolveEffectiveWorldFilter(
  worldFilter: CharacterWorldFilterValue,
  options: CharacterWorldFilterOptions
): CharacterWorldFilterValue {
  if (!worldFilter || !options.hasAnyWorldAssociation) return "";
  if (worldFilter === STANDALONE_WORLD_FILTER) {
    return options.standaloneCount > 0 ? STANDALONE_WORLD_FILTER : "";
  }
  return options.worlds.some((w) => w.id === worldFilter) ? worldFilter : "";
}

/**
 * Match a search query against a world's display name or normalized hyphenated slug.
 */
export function matchesCharacterWorldSearch(
  world: WorldRecord | undefined,
  rawQuery: string
): boolean {
  if (!world) return false;
  const q = rawQuery.trim().toLowerCase();
  if (!q) return false;

  const cleanQ = q.startsWith("#") ? q.slice(1).trim() : q;
  const worldLower = world.name.toLowerCase();
  if (worldLower.includes(q)) return true;
  if (cleanQ.length > 0 && worldLower.includes(cleanQ)) return true;

  const slugQ = normalizeWorldSearchSlug(cleanQ);
  if (slugQ.length > 0 && normalizeWorldSearchSlug(world.name).includes(slugQ)) {
    return true;
  }
  return false;
}

/**
 * Filter characters by an ID-keyed world filter and forgiving text search (AND composition).
 */
export function filterCharactersWithWorld(
  characters: readonly CharacterRecord[],
  worldMap: ReadonlyMap<string, WorldRecord>,
  { query, worldFilter, includeTagline = false }: FilterCharactersWithWorldParams
): CharacterRecord[] {
  const q = query.trim().toLowerCase();
  const cleanQ = q.startsWith("#") ? q.slice(1).trim() : q;

  return characters.filter((char) => {
    const associatedWorld = char.world_id
      ? worldMap.get(char.world_id)
      : undefined;

    if (worldFilter === STANDALONE_WORLD_FILTER) {
      if (associatedWorld) return false;
    } else if (worldFilter) {
      if (!associatedWorld || associatedWorld.id !== worldFilter) return false;
    }

    if (!q) return true;

    if (char.name.toLowerCase().includes(q)) return true;
    if (
      includeTagline &&
      char.tagline &&
      char.tagline.toLowerCase().includes(q)
    ) {
      return true;
    }
    if (
      char.tags &&
      char.tags.some(
        (tag) =>
          tag.toLowerCase().includes(q) ||
          (cleanQ.length > 0 && tag.toLowerCase().includes(cleanQ))
      )
    ) {
      return true;
    }
    if (matchesCharacterWorldSearch(associatedWorld, q)) return true;

    return false;
  });
}

/**
 * Non-mutating stable partition placing characters associated with `preferredWorldId` first.
 */
export function prioritizeCharactersByWorld(
  characters: readonly CharacterRecord[],
  preferredWorldId?: string | null
): CharacterRecord[] {
  if (!preferredWorldId) return [...characters];
  const preferred: CharacterRecord[] = [];
  const others: CharacterRecord[] = [];
  for (const char of characters) {
    if (char.world_id === preferredWorldId) {
      preferred.push(char);
    } else {
      others.push(char);
    }
  }
  return [...preferred, ...others];
}

/**
 * Group active characters linked to `worldId` by their `default_starting_location_id`.
 */
export function buildDefaultStartingCharsByLocationId(
  characters: readonly CharacterRecord[],
  worldId?: string | null
): Record<string, string[]> {
  if (!worldId) return {};
  const grouped: Record<string, string[]> = {};
  for (const char of characters) {
    if (
      char.pending_deletion ||
      char.world_id !== worldId ||
      !char.default_starting_location_id
    ) {
      continue;
    }
    const locId = char.default_starting_location_id;
    (grouped[locId] ??= []).push(char.name);
  }
  for (const names of Object.values(grouped)) {
    names.sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));
  }
  return grouped;
}
