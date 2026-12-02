import { describe, expect, it } from "vitest";
import type { CharacterRecord, WorldRecord } from "../../types";
import {
  STANDALONE_WORLD_FILTER,
  buildCharacterWorldFilterOptions,
  buildWorldMap,
  filterCharactersWithWorld,
  matchesCharacterWorldSearch,
  normalizeWorldSearchSlug,
  prioritizeCharactersByWorld,
  resolveEffectiveWorldFilter,
} from "../characterWorldFilter";

function makeWorld(overrides: Partial<WorldRecord> = {}): WorldRecord {
  return {
    id: overrides.id ?? "world_1",
    name: overrides.name ?? "The Green Lie",
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Megacity.",
      tech_or_magic_rules: "Cyberware.",
      starting_timestamp: "2094-11-14 20:00",
    },
    locations: [],
    edges: [],
    lore_nodes: [],
    pending_deletion: false,
    created_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: overrides.id ?? "char_1",
    world_id: overrides.world_id ?? null,
    name: overrides.name ?? "Yulia Halim",
    tagline: overrides.tagline ?? "Street doc",
    physical_appearance: "",
    core_persona: "",
    initial_message: "",
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0,
      arousal: 0.3,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Intel",
      default_plan: "Wait",
    },
    memory_shards: [],
    tags: overrides.tags ?? [],
    creator: "",
    creator_notes: "",
    portraits: {},
    gallery: [],
    pending_deletion: false,
    version: 1,
    created_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

describe("characterWorldFilter", () => {
  describe("normalizeWorldSearchSlug", () => {
    it("normalizes spaces, repeated spaces, hyphens, and preserves Unicode", () => {
      expect(normalizeWorldSearchSlug("  The   Green  Lie  ")).toBe("the-green-lie");
      expect(normalizeWorldSearchSlug("Sector 7 - Lower")).toBe("sector-7-lower");
      expect(normalizeWorldSearchSlug("  --Neo  Veridia--  ")).toBe("neo-veridia");
      expect(normalizeWorldSearchSlug("東京 サイバー")).toBe("東京-サイバー");
      expect(normalizeWorldSearchSlug("   ")).toBe("");
      expect(normalizeWorldSearchSlug("-".repeat(5000) + "a")).toBe("a");
    });
  });

  describe("buildCharacterWorldFilterOptions", () => {
    it("counts associated worlds and standalone characters, excluding 0-character worlds", () => {
      const worlds = [
        makeWorld({ id: "w_empty", name: "Empty World" }),
        makeWorld({ id: "w_b", name: "Solaris Outpost" }),
        makeWorld({ id: "w_a", name: "The Green Lie" }),
      ];
      const chars = [
        makeCharacter({ id: "c1", name: "Yulia", world_id: "w_a" }),
        makeCharacter({ id: "c2", name: "Rex", world_id: "w_a" }),
        makeCharacter({ id: "c3", name: "Nova", world_id: "w_b" }),
        makeCharacter({ id: "c4", name: "Solo", world_id: null }),
        makeCharacter({ id: "c5", name: "Dangling", world_id: "w_deleted" }),
      ];

      const options = buildCharacterWorldFilterOptions(chars, buildWorldMap(worlds));
      expect(options.hasAnyWorldAssociation).toBe(true);
      expect(options.standaloneCount).toBe(2);
      expect(options.worlds).toEqual([
        { id: "w_b", name: "Solaris Outpost", count: 1 },
        { id: "w_a", name: "The Green Lie", count: 2 },
      ]);
    });

    it("sorts preferredWorldId first when present and keeps duplicate names distinct by id", () => {
      const worlds = [
        makeWorld({ id: "w_dup_1", name: "The Sprawl" }),
        makeWorld({ id: "w_dup_2", name: "The Sprawl" }),
        makeWorld({ id: "w_alpha", name: "Alpha Station" }),
      ];
      const chars = [
        makeCharacter({ id: "c1", world_id: "w_alpha" }),
        makeCharacter({ id: "c2", world_id: "w_dup_1" }),
        makeCharacter({ id: "c3", world_id: "w_dup_2" }),
      ];

      const options = buildCharacterWorldFilterOptions(
        chars,
        buildWorldMap(worlds),
        "w_dup_2"
      );
      expect(options.worlds.map((w) => w.id)).toEqual([
        "w_dup_2",
        "w_alpha",
        "w_dup_1",
      ]);
    });

    it("sets hasAnyWorldAssociation false when no character belongs to an active world", () => {
      const worlds = [makeWorld({ id: "w1", name: "The Green Lie" })];
      const chars = [makeCharacter({ id: "c1", world_id: null })];

      const options = buildCharacterWorldFilterOptions(chars, buildWorldMap(worlds));
      expect(options.hasAnyWorldAssociation).toBe(false);
      expect(options.worlds).toEqual([]);
      expect(options.standaloneCount).toBe(1);
    });
  });

  describe("resolveEffectiveWorldFilter", () => {
    const options = {
      hasAnyWorldAssociation: true,
      worlds: [{ id: "w1", name: "The Green Lie", count: 1 }],
      standaloneCount: 1,
    };

    it("keeps valid world IDs and standalone when present", () => {
      expect(resolveEffectiveWorldFilter("", options)).toBe("");
      expect(resolveEffectiveWorldFilter("w1", options)).toBe("w1");
      expect(
        resolveEffectiveWorldFilter(STANDALONE_WORLD_FILTER, options)
      ).toBe(STANDALONE_WORLD_FILTER);
    });

    it("drops stale/deleted world IDs and standalone when count is 0", () => {
      expect(resolveEffectiveWorldFilter("w_deleted", options)).toBe("");
      expect(
        resolveEffectiveWorldFilter(STANDALONE_WORLD_FILTER, {
          ...options,
          standaloneCount: 0,
        })
      ).toBe("");
      expect(
        resolveEffectiveWorldFilter(STANDALONE_WORLD_FILTER, {
          hasAnyWorldAssociation: false,
          worlds: [],
          standaloneCount: 2,
        })
      ).toBe("");
    });
  });

  describe("filterCharactersWithWorld & matchesCharacterWorldSearch", () => {
    const worldA = makeWorld({ id: "w_a", name: "The Green Lie" });
    const worldUnicode = makeWorld({ id: "w_jp", name: "東京 サイバー" });
    const worldMap = buildWorldMap([worldA, worldUnicode]);
    const chars = [
      makeCharacter({
        id: "c1",
        name: "Yulia Halim",
        tagline: "Canopy medic",
        tags: ["medic", "paranoid"],
        world_id: "w_a",
      }),
      makeCharacter({
        id: "c2",
        name: "Kael Vex",
        tagline: "Data courier",
        tags: ["courier"],
        world_id: "w_a",
      }),
      makeCharacter({
        id: "c3",
        name: "Rei",
        tagline: "Drone pilot",
        tags: ["pilot"],
        world_id: "w_jp",
      }),
      makeCharacter({
        id: "c4",
        name: "Drifter",
        tagline: "Wanderer",
        tags: ["nomad"],
        world_id: null,
      }),
    ];

    it("matches raw world names, hyphenated slugs, #-prefixed queries, and Unicode names", () => {
      expect(matchesCharacterWorldSearch(worldA, "green lie")).toBe(true);
      expect(matchesCharacterWorldSearch(worldA, "the-green-lie")).toBe(true);
      expect(matchesCharacterWorldSearch(worldA, "#the-green-lie")).toBe(true);
      expect(matchesCharacterWorldSearch(worldUnicode, "東京-サイバー")).toBe(true);
      expect(matchesCharacterWorldSearch(undefined, "green")).toBe(false);
    });

    it("composes worldFilter and search query with AND semantics", () => {
      const onlyKael = filterCharactersWithWorld(chars, worldMap, {
        query: "courier",
        worldFilter: "w_a",
        includeTagline: true,
      });
      expect(onlyKael.map((c) => c.id)).toEqual(["c2"]);

      const standalone = filterCharactersWithWorld(chars, worldMap, {
        query: "",
        worldFilter: STANDALONE_WORLD_FILTER,
        includeTagline: true,
      });
      expect(standalone.map((c) => c.id)).toEqual(["c4"]);
    });

    it("respects includeTagline false vs true and reflects world renames", () => {
      expect(
        filterCharactersWithWorld(chars, worldMap, {
          query: "Canopy",
          worldFilter: "",
          includeTagline: false,
        })
      ).toEqual([]);
      expect(
        filterCharactersWithWorld(chars, worldMap, {
          query: "Canopy",
          worldFilter: "",
          includeTagline: true,
        }).map((c) => c.id)
      ).toEqual(["c1"]);

      const renamedMap = buildWorldMap([
        makeWorld({ id: "w_a", name: "Emerald Vault" }),
      ]);
      expect(
        filterCharactersWithWorld(chars, renamedMap, {
          query: "emerald-vault",
          worldFilter: "",
          includeTagline: false,
        }).map((c) => c.id)
      ).toEqual(["c1", "c2"]);
    });
  });

  describe("prioritizeCharactersByWorld", () => {
    it("places characters from preferredWorldId first without mutating input", () => {
      const c1 = makeCharacter({ id: "c1", world_id: "w_other" });
      const c2 = makeCharacter({ id: "c2", world_id: "w_pref" });
      const c3 = makeCharacter({ id: "c3", world_id: null });
      const c4 = makeCharacter({ id: "c4", world_id: "w_pref" });
      const original = [c1, c2, c3, c4];

      const sorted = prioritizeCharactersByWorld(original, "w_pref");
      expect(sorted.map((c) => c.id)).toEqual(["c2", "c4", "c1", "c3"]);
      expect(original.map((c) => c.id)).toEqual(["c1", "c2", "c3", "c4"]);
    });
  });
});
