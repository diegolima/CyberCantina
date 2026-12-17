import {
  hasItemFlag,
  type CharacterDefaultRoutineSpec,
  type ItemFlag,
  type ItemInstance,
  type MovementLinkOverride,
  type PersonaLoreEntry,
  type WorldRecord,
} from "../../types";

export function sanitizeItemUnlockLinksForWorld(
  links: readonly MovementLinkOverride[] | undefined | null,
  world?: WorldRecord | null
): MovementLinkOverride[] {
  if (!world || !links || links.length === 0) return [];
  const validLocIds = new Set(world.locations.map((l) => l.id));
  const checkEdges = (world.edges?.length ?? 0) > 0;
  const validEdgePairs = checkEdges
    ? new Set(world.edges.map((e) => `${e.from_location_id}=>${e.to_location_id}`))
    : null;
  return links.filter((ov) => {
    if (
      ov.from_location_id === ov.to_location_id ||
      !validLocIds.has(ov.from_location_id) ||
      !validLocIds.has(ov.to_location_id)
    ) {
      return false;
    }
    if (!validEdgePairs) return true;
    return (
      validEdgePairs.has(`${ov.from_location_id}=>${ov.to_location_id}`) ||
      (ov.bidirectional !== false &&
        validEdgePairs.has(`${ov.to_location_id}=>${ov.from_location_id}`))
    );
  });
}

/**
 * Strip world-bound artifact flags/lore links and `unlocks_links` from items when switching to a world
 * that does not contain those artifacts or map passages.
 */
export function unlinkForeignArtifactsForWorld(
  items: ItemInstance[],
  nextWorld?: WorldRecord | null
): ItemInstance[] {
  const nextArtIds = new Set(
    (nextWorld?.lore_nodes ?? [])
      .filter((ln) => ln.category === "artifact" && !ln.location_id)
      .map((ln) => ln.id)
  );
  return items.map((it) => {
    const cleanUnlocks = sanitizeItemUnlockLinksForWorld(it.unlocks_links, nextWorld);
    if (it.lore_id && nextArtIds.has(it.lore_id)) {
      return { ...it, unlocks_links: cleanUnlocks };
    }
    return {
      ...it,
      flags: it.flags.filter((f) => f !== "artifact"),
      lore_id: null,
      unlocks_links: cleanUnlocks,
    };
  });
}

/**
 * Sanitize equipped/inventory items prior to saving via `api.updateCharacter`.
 */
export function sanitizeInspectorItemsForSave(
  list: ItemInstance[],
  selectedWorldArtifactIds: ReadonlySet<string>,
  selectedWorld?: WorldRecord | null
): ItemInstance[] {
  return list
    .map((it) => {
      const cleanName = it.name.trim();
      const validArtifact =
        hasItemFlag(it, "artifact") &&
        Boolean(it.lore_id) &&
        selectedWorldArtifactIds.has(it.lore_id as string);
      const cleanFlags: ItemFlag[] = [];
      if (hasItemFlag(it, "permanent")) cleanFlags.push("permanent");
      if (validArtifact) cleanFlags.push("artifact");
      const cleanUnlocks =
        selectedWorld !== undefined
          ? sanitizeItemUnlockLinksForWorld(it.unlocks_links, selectedWorld)
          : it.unlocks_links ?? [];
      const cleanKeywords = Array.from(
        new Set(
          (it.trigger_keywords ?? [])
            .map((kw) => kw.trim().toLowerCase())
            .filter(Boolean)
        )
      );
      return {
        ...it,
        name: cleanName,
        note: (it.note ?? "").trim().slice(0, 300),
        directives: (it.directives ?? "").trim().slice(0, 300),
        flags: cleanFlags,
        lore_id: validArtifact ? it.lore_id ?? null : null,
        unlocks_links: cleanUnlocks,
        ...(it.is_secret !== undefined ? { is_secret: Boolean(it.is_secret) } : {}),
        ...(it.trigger_keywords !== undefined ? { trigger_keywords: cleanKeywords } : {}),
      };
    })
    .filter((it) => it.name.length > 0);
}

/** Sanitize character disclosable lore entries prior to saving via `api.updateCharacter`. */
export function sanitizeInspectorLoreEntriesForSave(
  entries: readonly PersonaLoreEntry[]
): PersonaLoreEntry[] {
  return entries
    .map((entry, idx) => ({
      id: entry.id?.trim() || `lore_${Date.now()}_${idx}`,
      title: (entry.title ?? "").trim(),
      content: (entry.content ?? "").trim(),
      is_secret: entry.is_secret !== undefined ? Boolean(entry.is_secret) : true,
      trigger_keywords: Array.from(
        new Set(
          (entry.trigger_keywords ?? [])
            .map((kw) => kw.trim().toLowerCase())
            .filter(Boolean)
        )
      ),
    }))
    .filter((entry) => entry.title.length > 0 && entry.content.length > 0);
}

/**
 * Return `locationId` only if it is a valid starting location on `world`.
 * World-bundled characters may start at any active location on their world.
 */
export function sanitizeDefaultStartingLocationForSave(
  locationId: string,
  world?: WorldRecord | null,
  options?: { allowAnyWorldLocation?: boolean }
): string | null {
  if (!locationId || !world) return null;
  const allowAny = Boolean(options?.allowAnyWorldLocation);
  const ok = world.locations.some(
    (loc) =>
      loc.id === locationId &&
      (allowAny || (Boolean(loc.is_character_starting_location) && !loc.is_starting_location))
  );
  return ok ? locationId : null;
}

/**
 * Prune any removed locations/edges from a character's `default_routine` before save.
 */
export function sanitizeDefaultRoutineForSave(
  routine: CharacterDefaultRoutineSpec | null | undefined,
  world?: WorldRecord | null
): CharacterDefaultRoutineSpec | null {
  if (!routine || !world || !routine.routine_entries?.length) return null;
  const validLocIds = new Set(world.locations.map((l) => l.id));
  const keptEntries = routine.routine_entries.filter(
    (e) => Boolean(e.location_id) && validLocIds.has(e.location_id)
  );
  if (keptEntries.length === 0) return null;
  const checkEdges = (world.edges?.length ?? 0) > 0;
  const validEdgePairs = checkEdges
    ? new Set(world.edges.map((e) => `${e.from_location_id}=>${e.to_location_id}`))
    : null;
  const filterOverrides = (ovs: readonly MovementLinkOverride[]) =>
    ovs.filter((ov) => {
      if (
        ov.from_location_id === ov.to_location_id ||
        !validLocIds.has(ov.from_location_id) ||
        !validLocIds.has(ov.to_location_id)
      ) {
        return false;
      }
      if (!validEdgePairs) return true;
      return (
        validEdgePairs.has(`${ov.from_location_id}=>${ov.to_location_id}`) ||
        (Boolean(ov.bidirectional) &&
          validEdgePairs.has(`${ov.to_location_id}=>${ov.from_location_id}`))
      );
    });
  const rawSpeed = Number(routine.unit_speed_modifier);
  const speed = Number.isFinite(rawSpeed) ? Math.max(0.25, Math.min(10, rawSpeed)) : 1.0;
  return {
    routine_entries: keptEntries,
    unit_speed_modifier: speed,
    known_secret_links: filterOverrides(routine.known_secret_links ?? []),
    bypass_blocked_links: filterOverrides(routine.bypass_blocked_links ?? []),
  };
}
