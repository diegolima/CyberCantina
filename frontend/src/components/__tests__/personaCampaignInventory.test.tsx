import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  LoreNode,
  PersonaItemInstance,
  PersonaRecord,
  PersonaTurnStateSnapshot,
} from "../../types";
import { CodexCharacterDetail } from "../world/CodexCharacterDetail";
import { CodexDetailPane } from "../world/codex/CodexDetailPane";
import { CampaignPersonaInventoryTab } from "../world/codexCharacter/CampaignPersonaInventoryTab";
import {
  PersonaInventoryItemCard,
  buildPersonaItemUpdatePayload,
  resolveInitialEditLoreId,
} from "../world/codexCharacter/PersonaInventoryItemCard";

function makePersona(): PersonaRecord {
  return {
    id: "persona_1",
    owner_id: "user_1",
    name: "Kaelen Mercer",
    tagline: "Dockyard smuggler",
    species: "Human",
    age: "31",
    age_is_secret: true,
    persona_bio: "Runs contraband across the orbital ring.",
    equipped: [
      {
        id: "item_coat",
        name: "Reinforced Coat",
        note: "Matte ceramic lining.",
        flags: [],
        lore_id: null,
        is_secret: false,
        trigger_keywords: ["coat"],
      },
    ],
    inventory: [
      {
        id: "item_seal",
        name: "Obsidian Seal",
        note: "Stamped Syndicate sigil.",
        flags: ["permanent", "artifact"],
        lore_id: "lore_art_1",
        is_secret: true,
        trigger_keywords: ["seal", "obsidian"],
      },
      {
        id: "item_relic",
        name: "Dead Relic",
        note: "",
        flags: ["artifact"],
        lore_id: "lore_tombstoned",
        is_secret: true,
        trigger_keywords: ["relic"],
      },
    ],
    lore_entries: [],
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeWorldArtifacts(): LoreNode[] {
  return [
    {
      id: "lore_art_1",
      world_id: "w1",
      title: "Obsidian Seal Lore",
      category: "artifact",
      content: "Grants access to Syndicate docks.",
      entity_tags: ["obsidian", "seal"],
    },
  ];
}

describe("Campaign Persona Inventory UI & Codex Tabs", () => {
  it("renders editable campaign controls, badges, and artifact fallback in CampaignPersonaInventoryTab", () => {
    const persona = makePersona();
    const html = renderToStaticMarkup(
      <CampaignPersonaInventoryTab
        persona={persona}
        equippedList={persona.equipped}
        inventoryList={persona.inventory}
        worldArtifactNodes={makeWorldArtifacts()}
        activeWorldName="Test Sector"
        isCampaignMode={true}
        isMutatingLocked={false}
        isActive={true}
        onPersonaItemAction={() => {}}
        onJumpToLore={() => {}}
      />
    );

    expect(html).toContain("Live Campaign Inventory.");
    expect(html).toContain("Applies next turn");
    expect(html).toContain("Add Item");
    expect(html).toContain("Carried (Secret)");
    expect(html).toContain("Equipped (Public)");
    expect(html).toContain("Reinforced Coat");
    expect(html).toContain("Public");
    expect(html).toContain("Unequip");
    expect(html).toContain("Obsidian Seal");
    expect(html).toContain("Secret");
    expect(html).toContain("Permanent");
    expect(html).toContain("Artifact: Obsidian Seal Lore");
    expect(html).toContain("Equip");
    // Tombstoned / missing lore_id renders graceful fallback badge without broken jump link
    expect(html).toContain("Dead Relic");
    const jumpMatches = html.match(/codex-artifact-jump/g) || [];
    expect(jumpMatches).toHaveLength(1);
    expect(html).toContain(" Artifact</span>");
  });

  it("renders read-only Inventory without Quick-Add or mutation buttons outside campaign mode", () => {
    const persona = makePersona();
    const html = renderToStaticMarkup(
      <CampaignPersonaInventoryTab
        persona={persona}
        equippedList={persona.equipped}
        inventoryList={persona.inventory}
        worldArtifactNodes={makeWorldArtifacts()}
        isCampaignMode={false}
        isMutatingLocked={false}
        isActive={true}
        onPersonaItemAction={() => {}}
      />
    );

    expect(html).not.toContain("Live Campaign Inventory.");
    expect(html).not.toContain("Add Item");
    expect(html).not.toContain(">Equip<");
    expect(html).not.toContain(">Unequip<");
    expect(html).not.toContain("item-remove-btn");
    expect(html).toContain("Reinforced Coat");
    expect(html).toContain("Obsidian Seal");
  });

  it("disables mutation controls when isMutatingLocked is true", () => {
    const persona = makePersona();
    const html = renderToStaticMarkup(
      <CampaignPersonaInventoryTab
        persona={persona}
        equippedList={persona.equipped}
        inventoryList={persona.inventory}
        worldArtifactNodes={makeWorldArtifacts()}
        activeWorldName="Test Sector"
        isCampaignMode={true}
        isMutatingLocked={true}
        isActive={true}
        onPersonaItemAction={() => {}}
      />
    );

    expect(html).toContain('disabled="" title="Locked while turn/Clerk is running"');
    expect((html.match(/disabled=""/g) || []).length).toBeGreaterThanOrEqual(4);
  });

  it("renders expanded PersonaInventoryItemCard controls in editable and read-only states", () => {
    const persona = makePersona();
    const sealItem = persona.inventory[0];
    const editableHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={sealItem}
        bucket="inventory"
        canEdit={true}
        effectiveLocked={false}
        isExpanded={true}
        isSavingItemEdit={false}
        activeWorldName="Test Sector"
        worldArtifactNodes={makeWorldArtifacts()}
        linkedTitle="Obsidian Seal Lore"
        editItemName={sealItem.name}
        editItemNote={sealItem.note}
        editIsSecret={true}
        editTriggerKeywords={["seal", "obsidian"]}
        editIsPermanent={true}
        editIsArtifact={true}
        editLoreId="lore_art_1"
        onChangeEditName={() => {}}
        onChangeEditNote={() => {}}
        onToggleEditSecret={() => {}}
        onChangeEditTriggerKeywords={() => {}}
        onChangeEditPermanent={() => {}}
        onChangeEditArtifact={() => {}}
        onChangeEditLoreId={() => {}}
        onToggleExpand={() => {}}
        onMoveBucket={() => {}}
        onRemove={() => {}}
        onCancelEdit={() => {}}
        onSaveEdit={() => {}}
      />
    );
    expect(editableHtml).toContain("Reveal Trigger Keywords");
    expect(editableHtml).toContain("tag-chips-field-wrap");
    expect(editableHtml).toContain("Secret (Concealed from NPCs &amp; Narrator)");
    expect(editableHtml).toContain("Equip auto-sets Public; Unequip auto-sets Secret (editable here).");
    expect(editableHtml).toContain("Requires confirmation before removing");
    expect(editableHtml).toContain("Linked World Artifact Lore Entry");
    expect(editableHtml).toContain("Save Item");

    // Artifact checked without world artifacts -> disables Save and shows world warning
    const emptyArtHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={sealItem}
        bucket="inventory"
        canEdit={true}
        effectiveLocked={false}
        isExpanded={true}
        isSavingItemEdit={false}
        activeWorldName="Test Sector"
        worldArtifactNodes={[]}
        editItemName={sealItem.name}
        editItemNote={sealItem.note}
        editIsSecret={true}
        editTriggerKeywords={["seal"]}
        editIsPermanent={false}
        editIsArtifact={true}
        editLoreId=""
        onChangeEditName={() => {}}
        onChangeEditNote={() => {}}
        onToggleEditSecret={() => {}}
        onChangeEditTriggerKeywords={() => {}}
        onChangeEditPermanent={() => {}}
        onChangeEditArtifact={() => {}}
        onChangeEditLoreId={() => {}}
        onToggleExpand={() => {}}
        onMoveBucket={() => {}}
        onRemove={() => {}}
        onCancelEdit={() => {}}
        onSaveEdit={() => {}}
      />
    );
    expect(emptyArtHtml).toContain("entries exist in");
    expect(emptyArtHtml).toContain("Test Sector");
    expect(emptyArtHtml).toContain("disabled=\"\"");

    // Read-only expanded hides edit-only instructions and Save button
    const readOnlyHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={sealItem}
        bucket="inventory"
        canEdit={false}
        effectiveLocked={true}
        isExpanded={true}
        isSavingItemEdit={false}
        worldArtifactNodes={makeWorldArtifacts()}
        linkedTitle="Obsidian Seal Lore"
        editItemName={sealItem.name}
        editItemNote={sealItem.note}
        editIsSecret={true}
        editTriggerKeywords={["seal"]}
        editIsPermanent={true}
        editIsArtifact={true}
        editLoreId="lore_art_1"
        onChangeEditName={() => {}}
        onChangeEditNote={() => {}}
        onToggleEditSecret={() => {}}
        onChangeEditTriggerKeywords={() => {}}
        onChangeEditPermanent={() => {}}
        onChangeEditArtifact={() => {}}
        onChangeEditLoreId={() => {}}
        onToggleExpand={() => {}}
        onMoveBucket={() => {}}
        onRemove={() => {}}
        onCancelEdit={() => {}}
        onSaveEdit={() => {}}
      />
    );
    expect(readOnlyHtml).not.toContain("Equip auto-sets Public");
    expect(readOnlyHtml).not.toContain("Save Item");
    expect(readOnlyHtml).toContain(">Close<");
  });

  it("buildPersonaItemUpdatePayload & resolveInitialEditLoreId preserve rename keyword sync and clear tombstoned lore", () => {
    const persona = makePersona();
    const sealItem = persona.inventory[0];
    const deadRelic = persona.inventory[1];

    expect(resolveInitialEditLoreId(sealItem, makeWorldArtifacts())).toBe("lore_art_1");
    expect(resolveInitialEditLoreId(deadRelic, makeWorldArtifacts())).toBe("");

    const renameWithoutKeywordEdit = buildPersonaItemUpdatePayload({
      item: sealItem,
      bucket: "inventory",
      trimmedName: "Syndicate Seal",
      trimmedNote: sealItem.note,
      nextFlags: ["permanent", "artifact"],
      isArtifact: true,
      editLoreId: "lore_art_1",
      isSecret: true,
      editTriggerKeywords: ["seal", "obsidian"],
    });
    expect(renameWithoutKeywordEdit.target).toBe("inventory");
    expect("trigger_keywords" in renameWithoutKeywordEdit).toBe(false);

    const renameWithKeywordEdit = buildPersonaItemUpdatePayload({
      item: sealItem,
      bucket: "inventory",
      trimmedName: "Syndicate Seal",
      trimmedNote: sealItem.note,
      nextFlags: ["permanent", "artifact"],
      isArtifact: true,
      editLoreId: "lore_art_1",
      isSecret: true,
      editTriggerKeywords: ["syndicate seal", "signet"],
    });
    expect(renameWithKeywordEdit.trigger_keywords).toEqual([
      "syndicate seal",
      "signet",
    ]);
  });

  it("renames Persona Gear to Inventory and splits Profile/Live rows in campaign mode", () => {
    const persona = makePersona();
    const turnState: PersonaTurnStateSnapshot = {
      turn_id: "t1",
      equipped: persona.equipped,
      inventory: persona.inventory,
      physical_stance: "standing",
      physical_context: "",
    };

    const campaignHtml = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="persona"
        persona={persona}
        personaTurnState={turnState}
        loreNodes={makeWorldArtifacts()}
        onJumpToLore={() => {}}
        isCampaignMode={true}
        onPersonaItemAction={() => {}}
      />
    );
    expect(campaignHtml).toContain("Profile");
    expect(campaignHtml).toContain("Live");
    expect(campaignHtml).toContain("Inventory");
    expect(campaignHtml).not.toContain("<span>Gear</span>");

    const libraryHtml = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="persona"
        persona={persona}
        loreNodes={makeWorldArtifacts()}
        onJumpToLore={() => {}}
        isCampaignMode={false}
      />
    );
    expect(libraryHtml).toContain("Inventory");
    expect(libraryHtml).not.toContain(">Live<");
    expect(libraryHtml).not.toContain("<span>Gear</span>");

    // Runtime fallback for legacy initialPersonaSubtab="gear"
    const legacyFallbackHtml = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="persona"
        persona={persona}
        loreNodes={makeWorldArtifacts()}
        onJumpToLore={() => {}}
        initialPersonaSubtab={"gear" as unknown as "inventory"}
        isCampaignMode={true}
        onPersonaItemAction={() => {}}
      />
    );
    expect(legacyFallbackHtml).toContain("Live Campaign Inventory.");
  });

  it("wires editable campaign persona inventory on both global-search and category CodexDetailPane sites", () => {
    const persona = makePersona();
    const turnState: PersonaTurnStateSnapshot = {
      turn_id: "t1",
      equipped: persona.equipped as PersonaItemInstance[],
      inventory: persona.inventory as PersonaItemInstance[],
    };

    const baseProps = {
      worldId: "w1",
      loreNodes: makeWorldArtifacts(),
      isCampaignMode: true,
      canEditWorldLore: false,
      unlockLore: false,
      revealedLoreIds: [],
      isMutatingLocked: false,
      activeSection: "major_characters" as const,
      activeSectionMeta: null,
      globalQuery: "",
      categoryQuery: "",
      globalMechanicsHits: [],
      editableLoreItems: [],
      visibleLocationFlat: [],
      majorCharacterItems: [
        {
          key: `persona:${persona.id}`,
          kind: "persona" as const,
          id: persona.id,
          title: persona.name,
          matchTier: 0 as const,
          persona,
        },
      ],
      activeMechanicsArticle: undefined,
      pendingWorldLoreTagDrafts: {},
      containers: [],
      locations: [],
      visitedContainerIds: [],
      activeWorldName: "Test Sector",
      activePersona: persona,
      effectivePersonaTurnState: turnState,
      resolvedCharacterNameMap: {},
      activeBranchTurns: [],
      resolvedPrimaryCharId: "char_1",
      effectiveLeafTurn: null,
      charFocusTarget: null,
      reclassifiedNotice: null,
      artifactUnlinkNotice: null,
      mobileTopicsSheetOpen: false,
      titleInputRef: { current: null },
      onMobileBackToList: () => {},
      onOpenMobileTopicsSheet: () => {},
      onOpenMechanicsTopic: () => {},
      onAddLoreEntry: () => {},
      onDismissMoveNotice: () => {},
      onCategoryChange: () => {},
      onFreezeOrder: () => {},
      onClearFreezeOrder: () => {},
      onUpdateLore: () => {},
      onDraftTagsChange: () => {},
      onDuplicateLore: () => {},
      onDeleteLore: () => {},
      onJumpToLoreId: () => {},
      onOpenOnMap: () => {},
      onEnlargeImage: () => {},
      onPersonaItemAction: () => {},
    };

    // 1. Global search hit render path
    const searchHtml = renderToStaticMarkup(
      <CodexDetailPane
        {...baseProps}
        isGlobalSearchMode={true}
        globalQuery="Kaelen"
        selectedEntryKey={`persona:${persona.id}`}
        globalSearchHits={[
          {
            key: `persona:${persona.id}`,
            id: persona.id,
            sectionId: "major_characters" as const,
            kind: "persona",
            title: persona.name,
            subtitle: "You",
            badgeLabel: "Player Persona",
            badgeClass: "codex-badge--emerald",
            matchTier: 1,
            persona,
          },
        ]}
      />
    );
    expect(searchHtml).toContain("Live Campaign Inventory.");
    expect(searchHtml).toContain("Add Item");

    // 2. Characters category render path
    const categoryHtml = renderToStaticMarkup(
      <CodexDetailPane
        {...baseProps}
        isGlobalSearchMode={false}
        selectedEntryKey={`persona:${persona.id}`}
        globalSearchHits={[]}
      />
    );
    expect(categoryHtml).toContain("Live Campaign Inventory.");
    expect(categoryHtml).toContain("Add Item");
  });
});
