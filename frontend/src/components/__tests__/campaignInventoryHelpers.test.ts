import { describe, expect, it } from "vitest";
import type { ItemInstance, LoreNode } from "../../types";
import {
  buildItemEditDraft,
  resolveInitialExpandedItemMatch,
  validateItemUpdateDraft,
} from "../world/codexCharacter/inventoryHelpers";

const SAMPLE_ARTIFACT_LORE: LoreNode = {
  id: "lore-art-1",
  world_id: "world-1",
  title: "Sunblade Schematic",
  content: "Forged in the old citadel.",
  category: "artifact",
  entity_tags: ["sunblade"],
};

const SAMPLE_ITEMS: ItemInstance[] = [
  {
    id: "item-1",
    name: "Plasma Cutter",
    note: "Reliable mining tool.",
    flags: ["permanent"],
    lore_id: null,
  },
  {
    id: "item-2",
    name: "Relic Core",
    note: "",
    flags: ["artifact"],
    lore_id: null,
  },
];

describe("CampaignCharacterInventoryTab inventoryHelpers", () => {
  it("buildItemEditDraft populates item fields and falls back to first artifact lore node", () => {
    const permanentDraft = buildItemEditDraft(SAMPLE_ITEMS[0], [SAMPLE_ARTIFACT_LORE]);
    expect(permanentDraft).toEqual({
      expandedItemId: "item-1",
      editItemName: "Plasma Cutter",
      editItemNote: "Reliable mining tool.",
      editItemDirectives: "",
      editIsPermanent: true,
      editIsArtifact: false,
      editLoreId: "",
    });

    const artifactDraft = buildItemEditDraft(SAMPLE_ITEMS[1], [SAMPLE_ARTIFACT_LORE]);
    expect(artifactDraft).toEqual({
      expandedItemId: "item-2",
      editItemName: "Relic Core",
      editItemNote: "",
      editItemDirectives: "",
      editIsPermanent: false,
      editIsArtifact: true,
      editLoreId: "lore-art-1",
    });
  });

  it("resolveInitialExpandedItemMatch handles delayed items, dedup, and clearing on null reset", () => {
    // Before items load, keeps lastApplied null so delayed items still apply later
    const waiting = resolveInitialExpandedItemMatch("item-2", null, []);
    expect(waiting).toEqual({ match: null, nextLastAppliedId: null });

    // Once items arrive, matches once and records applied id
    const matched = resolveInitialExpandedItemMatch("item-2", waiting.nextLastAppliedId, SAMPLE_ITEMS);
    expect(matched.match?.id).toBe("item-2");
    expect(matched.nextLastAppliedId).toBe("item-2");

    // Re-rendering with updated allItems for same applied id does not clobber user edits
    const deduped = resolveInitialExpandedItemMatch("item-2", matched.nextLastAppliedId, [...SAMPLE_ITEMS]);
    expect(deduped).toEqual({ match: null, nextLastAppliedId: "item-2" });

    // Clearing initialExpandedItemId resets tracking so re-selecting item-2 later opens it again
    const cleared = resolveInitialExpandedItemMatch(null, deduped.nextLastAppliedId, SAMPLE_ITEMS);
    expect(cleared).toEqual({ match: null, nextLastAppliedId: null });

    const reopened = resolveInitialExpandedItemMatch("item-2", cleared.nextLastAppliedId, SAMPLE_ITEMS);
    expect(reopened.match?.id).toBe("item-2");
    expect(reopened.nextLastAppliedId).toBe("item-2");
  });

  it("validateItemUpdateDraft validates blank names, note length, and artifact lore", () => {
    expect(
      validateItemUpdateDraft({
        name: "   ",
        note: "",
        isPermanent: false,
        isArtifact: false,
        loreId: "",
      })
    ).toEqual({ ok: false, error: "Item name cannot be empty." });

    expect(
      validateItemUpdateDraft({
        name: "Key",
        note: "a".repeat(301),
        isPermanent: false,
        isArtifact: false,
        loreId: "",
      })
    ).toEqual({ ok: false, error: "Mini-lore note cannot exceed 300 characters." });

    expect(
      validateItemUpdateDraft({
        name: "Relic",
        note: "",
        isPermanent: false,
        isArtifact: true,
        loreId: "",
      })
    ).toEqual({
      ok: false,
      error: "Please select a World Artifact Lore entry when marking an item as an Artifact.",
    });

    expect(
      validateItemUpdateDraft({
        name: "  Relic  ",
        note: "  Glowing  ",
        isPermanent: true,
        isArtifact: true,
        loreId: "lore-art-1",
      })
    ).toEqual({
      ok: true,
      update: {
        new_name: "Relic",
        note: "Glowing",
        flags: ["permanent", "artifact"],
        lore_id: "lore-art-1",
      },
    });
  });
});
