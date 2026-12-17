import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CharacterRecord,
  ItemInstance,
  LocationProp,
  PersonaItemInstance,
} from "../../types";
import { CharacterInventoryTab } from "../character/CharacterInventoryTab";
import { sanitizeInspectorItemsForSave } from "../character/characterInspectorHelpers";
import { MapPropCampaignForm } from "../map/MapPropCampaignForm";
import { MapPropEditorCard } from "../map/MapPropEditorCard";
import { MapPropsSection } from "../map/MapPropsSection";
import { cleanPersonaItemsForSave } from "../persona/personaEditorHelpers";
import { CampaignCharacterInventoryTab } from "../world/codexCharacter/CampaignCharacterInventoryTab";
import { CampaignCharacterItemEditForm } from "../world/codexCharacter/CampaignCharacterItemEditForm";
import {
  buildItemEditDraft,
  validateItemUpdateDraft,
} from "../world/codexCharacter/inventoryHelpers";
import {
  buildPersonaItemUpdatePayload,
  PersonaInventoryItemCard,
} from "../world/codexCharacter/PersonaInventoryItemCard";

const BASE_CHAR: CharacterRecord = {
  id: "char_npc",
  name: "Veyra",
  tagline: "Courier",
  core_persona: "",
  initial_message: "",
  equipped: [],
  inventory: [],
  voice_anchors: [],
  baseline_psyche: {
    mood_label: "Calm",
    valence: 0.5,
    arousal: 0.5,
    core_drive: "",
    core_fear: "",
    default_want: "",
    default_plan: "",
  },
  memory_shards: [],
  tags: [],
  creator: "",
  creator_notes: "",
  portraits: {},
  gallery: [],
  version: 1,
  created_at: "2026-01-01T00:00:00Z",
};

const ITEM_WITH_DIRECTIVES: ItemInstance = {
  id: "it_1",
  name: "Wax-Sealed Writ",
  note: "Bears a broken obsidian crest.",
  directives: "Do not break the seal unless speaking alone with the Magistrate.",
  flags: ["permanent"],
};

const ITEM_WITHOUT_DIRECTIVES: ItemInstance = {
  id: "it_2",
  name: "Brass Pocket Watch",
  note: "Stopped at midnight.",
  directives: "",
  flags: [],
};

const PERSONA_WITH_DIRECTIVES: PersonaItemInstance = {
  id: "pit_1",
  name: "Wax-Sealed Writ",
  note: "Bears a broken obsidian crest.",
  directives: "Insist on reading it aloud before opening the vault.",
  flags: [],
  is_secret: false,
  trigger_keywords: ["writ"],
};

const PERSONA_WITHOUT_DIRECTIVES: PersonaItemInstance = {
  id: "pit_2",
  name: "Field Lantern",
  note: "Brass storm lantern.",
  directives: "",
  flags: [],
  is_secret: false,
  trigger_keywords: ["lantern"],
};

const PROP_WITH_DIRECTIVES: LocationProp = {
  id: "prop_1",
  name: "Encoded Ledger",
  note: "Bound in sharkskin.",
  directives: "Refuse to hand it over without a signed chit.",
  flags: [],
  lore_id: null,
  is_hidden: false,
};

describe("Item Directives UI gating and preservation", () => {
  it("renders collapsed Directives pill in Library CharacterInventoryTab when populated", () => {
    const html = renderToStaticMarkup(
      <CharacterInventoryTab
        isActive={true}
        equipped={[ITEM_WITH_DIRECTIVES]}
        setEquipped={vi.fn()}
        inventory={[]}
        setInventory={vi.fn()}
        worldId=""
        selectedWorld={null}
        selectedWorldArtifacts={[]}
        selectedWorldArtifactTitleMap={new Map()}
        viewingHistory={false}
        markDirty={vi.fn()}
      />
    );
    expect(html).toContain("Directives");
  });

  it("renders Directives badge and textarea in World MapPropEditorCard", () => {
    const html = renderToStaticMarkup(
      <MapPropEditorCard
        prop={PROP_WITH_DIRECTIVES}
        isExpanded={true}
        isMutatingLocked={false}
        artifactOptions={[]}
        allLocations={[]}
        allEdges={[]}
        onToggleExpand={vi.fn()}
        onDelete={vi.fn()}
        onUpdate={vi.fn()}
        cardRef={vi.fn()}
        nameInputRef={vi.fn()}
      />
    );
    expect(html).toContain("Directives");
    expect(html).toContain("NPC Handling Directives");
    expect(html).toContain(PROP_WITH_DIRECTIVES.directives!);
  });

  it("hides Directives across all campaign views when unlockLore=false (Player Mode)", () => {
    const charTabHtml = renderToStaticMarkup(
      <CampaignCharacterInventoryTab
        character={BASE_CHAR}
        equippedList={[ITEM_WITH_DIRECTIVES]}
        inventoryList={[]}
        worldArtifactNodes={[]}
        isMutatingLocked={false}
        initialExpandedItemId={null}
        isActive={true}
        unlockLore={false}
        isPlayerControlledActor={false}
      />
    );
    expect(charTabHtml).not.toContain("Directives");
    expect(charTabHtml).not.toContain(ITEM_WITH_DIRECTIVES.directives!);

    const charEditHtml = renderToStaticMarkup(
      <CampaignCharacterItemEditForm
        item={ITEM_WITH_DIRECTIVES}
        editItemName={ITEM_WITH_DIRECTIVES.name}
        editItemNote={ITEM_WITH_DIRECTIVES.note}
        editItemDirectives={ITEM_WITH_DIRECTIVES.directives}
        editIsPermanent={true}
        editIsArtifact={false}
        editLoreId=""
        editUnlocksLinks={[]}
        worldArtifactNodes={[]}
        locations={[]}
        edges={[]}
        revealedEdgeIds={[]}
        unlockLore={false}
        isPlayerControlledActor={false}
        isSavingItemEdit={false}
        effectiveLocked={false}
        canEdit={true}
        onChangeName={vi.fn()}
        onChangeNote={vi.fn()}
        onChangeDirectives={vi.fn()}
        onChangePermanent={vi.fn()}
        onChangeArtifact={vi.fn()}
        onChangeLoreId={vi.fn()}
        onChangeUnlocksLinks={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />
    );
    expect(charEditHtml).not.toContain("NPC Handling Directives");
    expect(charEditHtml).not.toContain(ITEM_WITH_DIRECTIVES.directives!);

    const personaCardHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={PERSONA_WITH_DIRECTIVES}
        bucket="equipped"
        canEdit={true}
        effectiveLocked={false}
        isExpanded={true}
        isSavingItemEdit={false}
        worldArtifactNodes={[]}
        editItemName={PERSONA_WITH_DIRECTIVES.name}
        editItemNote={PERSONA_WITH_DIRECTIVES.note}
        editItemDirectives={PERSONA_WITH_DIRECTIVES.directives}
        editIsSecret={false}
        editTriggerKeywords={PERSONA_WITH_DIRECTIVES.trigger_keywords}
        editIsPermanent={false}
        editIsArtifact={false}
        editLoreId=""
        unlockLore={false}
        onChangeEditName={vi.fn()}
        onChangeEditNote={vi.fn()}
        onChangeEditDirectives={vi.fn()}
        onToggleEditSecret={vi.fn()}
        onChangeEditTriggerKeywords={vi.fn()}
        onChangeEditPermanent={vi.fn()}
        onChangeEditArtifact={vi.fn()}
        onChangeEditLoreId={vi.fn()}
        onToggleExpand={vi.fn()}
        onMoveBucket={vi.fn()}
        onRemove={vi.fn()}
        onCancelEdit={vi.fn()}
        onSaveEdit={vi.fn()}
      />
    );
    expect(personaCardHtml).not.toContain("Directives");
    expect(personaCardHtml).not.toContain(PERSONA_WITH_DIRECTIVES.directives!);

    const propsSectionHtml = renderToStaticMarkup(
      <MapPropsSection
        mode="campaign"
        isMutatingLocked={false}
        locationId="loc_1"
        locationName="Market"
        propsList={[PROP_WITH_DIRECTIVES]}
        savedInDb={true}
        unlockLore={false}
      />
    );
    expect(propsSectionHtml).not.toContain("Directives:");
    expect(propsSectionHtml).not.toContain(PROP_WITH_DIRECTIVES.directives!);

    const propFormHtml = renderToStaticMarkup(
      <MapPropCampaignForm
        mode="edit"
        locationName="Market"
        name={PROP_WITH_DIRECTIVES.name}
        onChangeName={vi.fn()}
        note={PROP_WITH_DIRECTIVES.note}
        onChangeNote={vi.fn()}
        directives={PROP_WITH_DIRECTIVES.directives}
        onChangeDirectives={vi.fn()}
        isHidden={false}
        onChangeHidden={vi.fn()}
        flags={[]}
        onChangeFlags={vi.fn()}
        loreId=""
        onChangeLoreId={vi.fn()}
        unlocksLinks={[]}
        onChangeUnlocksLinks={vi.fn()}
        artifactOptions={[]}
        allLocations={[]}
        allEdges={[]}
        revealedEdgeIds={[]}
        unlockLore={false}
        isSaving={false}
        isLocked={false}
        error={null}
        onCancel={vi.fn()}
        onSubmit={vi.fn()}
      />
    );
    expect(propFormHtml).not.toContain("NPC Handling Directives");
  });

  it("shows NPC Directives in GM Mode for NPCs, and dormant-only when populated on Possessed POV / Persona / Props", () => {
    // NPC in GM Mode shows field even when item.directives is empty
    const npcEmptyEditHtml = renderToStaticMarkup(
      <CampaignCharacterItemEditForm
        item={ITEM_WITHOUT_DIRECTIVES}
        editItemName={ITEM_WITHOUT_DIRECTIVES.name}
        editItemNote={ITEM_WITHOUT_DIRECTIVES.note}
        editItemDirectives=""
        editIsPermanent={false}
        editIsArtifact={false}
        editLoreId=""
        editUnlocksLinks={[]}
        worldArtifactNodes={[]}
        locations={[]}
        edges={[]}
        revealedEdgeIds={[]}
        unlockLore={true}
        isPlayerControlledActor={false}
        isSavingItemEdit={false}
        effectiveLocked={false}
        canEdit={true}
        onChangeName={vi.fn()}
        onChangeNote={vi.fn()}
        onChangeDirectives={vi.fn()}
        onChangePermanent={vi.fn()}
        onChangeArtifact={vi.fn()}
        onChangeLoreId={vi.fn()}
        onChangeUnlocksLinks={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />
    );
    expect(npcEmptyEditHtml).toContain("NPC Handling Directives");

    // Possessed POV actor in GM Mode hides empty directives, shows dormant when populated
    const povEmptyHtml = renderToStaticMarkup(
      <CampaignCharacterItemEditForm
        item={ITEM_WITHOUT_DIRECTIVES}
        editItemName={ITEM_WITHOUT_DIRECTIVES.name}
        editItemNote={ITEM_WITHOUT_DIRECTIVES.note}
        editItemDirectives=""
        editIsPermanent={false}
        editIsArtifact={false}
        editLoreId=""
        editUnlocksLinks={[]}
        worldArtifactNodes={[]}
        locations={[]}
        edges={[]}
        revealedEdgeIds={[]}
        unlockLore={true}
        isPlayerControlledActor={true}
        isSavingItemEdit={false}
        effectiveLocked={false}
        canEdit={true}
        onChangeName={vi.fn()}
        onChangeNote={vi.fn()}
        onChangeDirectives={vi.fn()}
        onChangePermanent={vi.fn()}
        onChangeArtifact={vi.fn()}
        onChangeLoreId={vi.fn()}
        onChangeUnlocksLinks={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />
    );
    expect(povEmptyHtml).not.toContain("NPC Handling Directives");
    expect(povEmptyHtml).not.toContain("NPC Directives (dormant while player-held)");

    const povPopulatedHtml = renderToStaticMarkup(
      <CampaignCharacterItemEditForm
        item={ITEM_WITH_DIRECTIVES}
        editItemName={ITEM_WITH_DIRECTIVES.name}
        editItemNote={ITEM_WITH_DIRECTIVES.note}
        editItemDirectives={ITEM_WITH_DIRECTIVES.directives}
        editIsPermanent={true}
        editIsArtifact={false}
        editLoreId=""
        editUnlocksLinks={[]}
        worldArtifactNodes={[]}
        locations={[]}
        edges={[]}
        revealedEdgeIds={[]}
        unlockLore={true}
        isPlayerControlledActor={true}
        isSavingItemEdit={false}
        effectiveLocked={false}
        canEdit={true}
        onChangeName={vi.fn()}
        onChangeNote={vi.fn()}
        onChangeDirectives={vi.fn()}
        onChangePermanent={vi.fn()}
        onChangeArtifact={vi.fn()}
        onChangeLoreId={vi.fn()}
        onChangeUnlocksLinks={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />
    );
    expect(povPopulatedHtml).toContain("NPC Directives (dormant while player-held)");

    // Persona item in GM Mode: empty hidden, populated shown dormant
    const personaEmptyHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={PERSONA_WITHOUT_DIRECTIVES}
        bucket="inventory"
        canEdit={true}
        effectiveLocked={false}
        isExpanded={true}
        isSavingItemEdit={false}
        worldArtifactNodes={[]}
        editItemName={PERSONA_WITHOUT_DIRECTIVES.name}
        editItemNote={PERSONA_WITHOUT_DIRECTIVES.note}
        editItemDirectives=""
        editIsSecret={false}
        editTriggerKeywords={[]}
        editIsPermanent={false}
        editIsArtifact={false}
        editLoreId=""
        unlockLore={true}
        onChangeEditName={vi.fn()}
        onChangeEditNote={vi.fn()}
        onChangeEditDirectives={vi.fn()}
        onToggleEditSecret={vi.fn()}
        onChangeEditTriggerKeywords={vi.fn()}
        onChangeEditPermanent={vi.fn()}
        onChangeEditArtifact={vi.fn()}
        onChangeEditLoreId={vi.fn()}
        onToggleExpand={vi.fn()}
        onMoveBucket={vi.fn()}
        onRemove={vi.fn()}
        onCancelEdit={vi.fn()}
        onSaveEdit={vi.fn()}
      />
    );
    expect(personaEmptyHtml).not.toContain("NPC Directives (dormant while player-held)");

    const personaPopulatedHtml = renderToStaticMarkup(
      <PersonaInventoryItemCard
        item={PERSONA_WITH_DIRECTIVES}
        bucket="equipped"
        canEdit={true}
        effectiveLocked={false}
        isExpanded={false}
        isSavingItemEdit={false}
        worldArtifactNodes={[]}
        editItemName={PERSONA_WITH_DIRECTIVES.name}
        editItemNote={PERSONA_WITH_DIRECTIVES.note}
        editItemDirectives={PERSONA_WITH_DIRECTIVES.directives}
        editIsSecret={false}
        editTriggerKeywords={PERSONA_WITH_DIRECTIVES.trigger_keywords}
        editIsPermanent={false}
        editIsArtifact={false}
        editLoreId=""
        unlockLore={true}
        onChangeEditName={vi.fn()}
        onChangeEditNote={vi.fn()}
        onChangeEditDirectives={vi.fn()}
        onToggleEditSecret={vi.fn()}
        onChangeEditTriggerKeywords={vi.fn()}
        onChangeEditPermanent={vi.fn()}
        onChangeEditArtifact={vi.fn()}
        onChangeEditLoreId={vi.fn()}
        onToggleExpand={vi.fn()}
        onMoveBucket={vi.fn()}
        onRemove={vi.fn()}
        onCancelEdit={vi.fn()}
        onSaveEdit={vi.fn()}
      />
    );
    expect(personaPopulatedHtml).toContain("Directives (dormant)");

    // Campaign Props in GM Mode show Directives preview and editor
    const propsSectionGmHtml = renderToStaticMarkup(
      <MapPropsSection
        mode="campaign"
        isMutatingLocked={false}
        locationId="loc_1"
        locationName="Market"
        propsList={[PROP_WITH_DIRECTIVES]}
        savedInDb={true}
        unlockLore={true}
      />
    );
    expect(propsSectionGmHtml).toContain(`Directives: ${PROP_WITH_DIRECTIVES.directives}`);

    const propFormGmHtml = renderToStaticMarkup(
      <MapPropCampaignForm
        mode="edit"
        locationName="Market"
        name={PROP_WITH_DIRECTIVES.name}
        onChangeName={vi.fn()}
        note={PROP_WITH_DIRECTIVES.note}
        onChangeNote={vi.fn()}
        directives={PROP_WITH_DIRECTIVES.directives}
        onChangeDirectives={vi.fn()}
        isHidden={false}
        onChangeHidden={vi.fn()}
        flags={[]}
        onChangeFlags={vi.fn()}
        loreId=""
        onChangeLoreId={vi.fn()}
        unlocksLinks={[]}
        onChangeUnlocksLinks={vi.fn()}
        artifactOptions={[]}
        allLocations={[]}
        allEdges={[]}
        revealedEdgeIds={[]}
        unlockLore={true}
        isSaving={false}
        isLocked={false}
        error={null}
        onCancel={vi.fn()}
        onSubmit={vi.fn()}
      />
    );
    expect(propFormGmHtml).toContain("NPC Handling Directives");
  });

  it("omits directives from update payloads when hidden and preserves/clamps directives in save helpers", () => {
    const draft = buildItemEditDraft(ITEM_WITH_DIRECTIVES, []);
    expect(draft.editItemDirectives).toBe(ITEM_WITH_DIRECTIVES.directives);

    // Player Mode edit omits `directives` key completely so backend keeps hidden value intact
    const hiddenResult = validateItemUpdateDraft({
      name: "Renamed Writ",
      note: "Updated note.",
      directives: "",
      includeDirectives: false,
      isPermanent: true,
      isArtifact: false,
      loreId: "",
    });
    expect(hiddenResult.ok).toBe(true);
    if (hiddenResult.ok) {
      expect("directives" in hiddenResult.update).toBe(false);
    }

    // GM Mode edit includes trimmed directives and validates <= 300 chars
    const shownResult = validateItemUpdateDraft({
      name: "Renamed Writ",
      note: "Updated note.",
      directives: "  Handle with tongs.  ",
      includeDirectives: true,
      isPermanent: true,
      isArtifact: false,
      loreId: "",
    });
    expect(shownResult.ok).toBe(true);
    if (shownResult.ok) {
      expect(shownResult.update.directives).toBe("Handle with tongs.");
    }

    const overLimit = validateItemUpdateDraft({
      name: "Writ",
      note: "",
      directives: "x".repeat(301),
      includeDirectives: true,
      isPermanent: false,
      isArtifact: false,
      loreId: "",
    });
    expect(overLimit.ok).toBe(false);

    // Persona payload preserves hidden directives when includeDirectives=false
    const personaHiddenPayload = buildPersonaItemUpdatePayload({
      item: PERSONA_WITH_DIRECTIVES,
      bucket: "equipped",
      trimmedName: "Renamed Writ",
      trimmedNote: "New note",
      trimmedDirectives: "",
      includeDirectives: false,
      nextFlags: [],
      isArtifact: false,
      editLoreId: "",
      isSecret: false,
      editTriggerKeywords: PERSONA_WITH_DIRECTIVES.trigger_keywords,
    });
    expect("directives" in personaHiddenPayload).toBe(false);

    const personaShownPayload = buildPersonaItemUpdatePayload({
      item: PERSONA_WITH_DIRECTIVES,
      bucket: "equipped",
      trimmedName: "Renamed Writ",
      trimmedNote: "New note",
      trimmedDirectives: "New directive",
      includeDirectives: true,
      nextFlags: [],
      isArtifact: false,
      editLoreId: "",
      isSecret: false,
      editTriggerKeywords: PERSONA_WITH_DIRECTIVES.trigger_keywords,
    });
    expect(personaShownPayload.directives).toBe("New directive");

    // Library Persona & Character Inspector save helpers preserve, trim, and clamp directives
    const cleanedPersona = cleanPersonaItemsForSave([
      { ...PERSONA_WITH_DIRECTIVES, directives: `  ${"a".repeat(320)}  ` },
    ]);
    expect(cleanedPersona[0].directives).toBe("a".repeat(300));

    const cleanedCharItems = sanitizeInspectorItemsForSave(
      [{ ...ITEM_WITH_DIRECTIVES, directives: `  ${"b".repeat(320)}  ` }],
      new Set()
    );
    expect(cleanedCharItems[0].directives).toBe("b".repeat(300));
  });
});
