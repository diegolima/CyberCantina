import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  PersonaRecord,
  WorldRecord,
} from "../../types";
import { buildDefaultStartingCharsByLocationId } from "../../utils/characterWorldFilter";
import { CharacterBaseTab } from "../character/CharacterBaseTab";
import { AddCampaignCharacterModal } from "../inspector/AddCampaignCharacterModal";
import { LocationInspectorForm } from "../map/drawer/LocationInspectorForm";
import { NewCampaignModal } from "../NewCampaignModal";
import { NewCampaignSoloRow } from "../newCampaign/NewCampaignSoloRow";
import { buildCreateCampaignPayload } from "../newCampaign/newCampaignInitializers";
import {
  reconcileOpeningFocus,
  reconcileStateOnWorldChange,
  resolveCharacterDefaultLocationId,
  resolveCharacterEffectiveLocations,
  resolveSharedDefaultLocationId,
} from "../newCampaignHelpers";

function makeWorld(
  id = "world_1",
  name = "Sector 9",
  extraLocs: LocationNode[] = []
): WorldRecord {
  return {
    id,
    name,
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Rainy arcology",
      tech_or_magic_rules: "Chrome",
      starting_timestamp: "2094-11-14 20:00",
    },
    containers: [],
    locations: [
      {
        id: `${id}_hub`,
        world_id: id,
        name: "Main Floor",
        summary: "Hub",
        description: "Central arrival hub.",
        environmental_tags: [],
        is_starting_location: true,
        is_character_starting_location: false,
        is_hub: true,
        starting_message: "Rain taps the glass.",
      },
      {
        id: `${id}_clinic`,
        world_id: id,
        name: "Back Clinic",
        summary: "Clinic",
        description: "Medbay.",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: true,
        is_hub: false,
      },
      {
        id: `${id}_dock`,
        world_id: id,
        name: "Cargo Dock",
        summary: "Dock",
        description: "Loading bay.",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: true,
        is_hub: false,
      },
      ...extraLocs,
    ],
    edges: [],
    lore_nodes: [],
    media: [],
    pending_deletion: false,
    created_at: "2026-12-10T00:00:00Z",
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: overrides.id ?? "char_1",
    world_id: overrides.world_id === undefined ? "world_1" : overrides.world_id,
    default_starting_location_id:
      overrides.default_starting_location_id === undefined
        ? null
        : overrides.default_starting_location_id,
    name: overrides.name ?? "Doc Mira",
    tagline: "Street medic",
    character_bio: "Runs the back clinic.",
    core_persona: "Calm under pressure.",
    initial_message: "Need stitches?",
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0.1,
      arousal: 0.3,
      core_drive: "Keep folks alive",
      core_fear: "Losing a patient",
      default_want: "Check inventory",
      default_plan: "Prep trauma kit",
    },
    memory_shards: [],
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    pending_deletion: false,
    version: 1,
    created_at: "2026-12-10T00:00:00Z",
    ...overrides,
  };
}

const PERSONA: PersonaRecord = {
  id: "pers_1",
  owner_id: "user_1",
  name: "Kael",
  tagline: "Courier",
  species: "Human",
  age: "29",
  age_is_secret: true,
  sex: "Male",
  pronouns: "he/him",
  persona_bio: "Runs deliveries.",
  tags: [],
  build_and_height: "178 cm",
  distinctive_features: [],
  physical_appearance: "",
  equipped: [],
  inventory: [],
  lore_entries: [],
  gallery: [],
  created_at: "2026-12-10T00:00:00Z",
  updated_at: "2026-12-10T00:00:00Z",
};

describe("Character Default Starting Location", () => {
  it("resolves character defaults only when world matches and room is a valid character starting location", () => {
    const worldA = makeWorld("world_1");
    const worldB = makeWorld("world_2");
    const doc = makeCharacter({
      id: "char_doc",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const standalone = makeCharacter({
      id: "char_solo",
      world_id: null,
      default_starting_location_id: "world_1_clinic",
    });
    const invalidLoc = makeCharacter({
      id: "char_bad",
      world_id: "world_1",
      default_starting_location_id: "world_1_hub",
    });

    expect(resolveCharacterDefaultLocationId(doc, worldA)).toBe("world_1_clinic");
    expect(resolveCharacterDefaultLocationId(doc, worldB)).toBe("");
    expect(resolveCharacterDefaultLocationId(standalone, worldA)).toBe("");
    expect(resolveCharacterDefaultLocationId(invalidLoc, worldA)).toBe("");

    const dockWorker = makeCharacter({
      id: "char_dock",
      world_id: "world_1",
      default_starting_location_id: "world_1_dock",
    });
    const nurse = makeCharacter({
      id: "char_nurse",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const intern = makeCharacter({
      id: "char_intern",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const noDefault = makeCharacter({
      id: "char_nodef",
      world_id: "world_1",
      default_starting_location_id: null,
    });
    expect(resolveSharedDefaultLocationId([doc, nurse], worldA)).toBe("world_1_clinic");
    expect(resolveSharedDefaultLocationId([doc, nurse, intern], worldA)).toBe("world_1_clinic");
    expect(resolveSharedDefaultLocationId([doc, noDefault], worldA)).toBe("");
    expect(resolveSharedDefaultLocationId([doc, dockWorker], worldA)).toBe("");
    expect(resolveSharedDefaultLocationId([doc], worldA)).toBe("");
  });

  it("respects explicit manual override back to Player Start and reverts when leaving a party", () => {
    const world = makeWorld("world_1");
    const doc = makeCharacter({
      id: "char_doc",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const courier = makeCharacter({
      id: "char_courier",
      world_id: "world_2",
      default_starting_location_id: "world_2_clinic",
    });

    // Default applies for matching world; other-world character falls back to hub
    const baseEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id, courier.id],
      startLocId: "world_1_hub",
      startInPartyIds: [],
      draftNpcParties: [],
      charLocationMap: {},
      selectedCharacters: [doc, courier],
      selectedWorld: world,
    });
    expect(baseEff).toEqual({
      char_doc: "world_1_clinic",
      char_courier: "world_1_hub",
    });

    // Explicit override to Player Start sticks
    const overriddenEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id],
      startLocId: "world_1_hub",
      startInPartyIds: [],
      draftNpcParties: [],
      charLocationMap: { char_doc: "world_1_hub" },
      selectedCharacters: [doc],
      selectedWorld: world,
    });
    expect(overriddenEff.char_doc).toBe("world_1_hub");

    // Joining Player Party forces hub; leaving Player Party reverts to default
    const playerPartyEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id],
      startLocId: "world_1_hub",
      startInPartyIds: [doc.id],
      draftNpcParties: [],
      charLocationMap: {},
      selectedCharacters: [doc],
      selectedWorld: world,
    });
    expect(playerPartyEff.char_doc).toBe("world_1_hub");
    const leftPlayerPartyEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id],
      startLocId: "world_1_hub",
      startInPartyIds: [],
      draftNpcParties: [],
      charLocationMap: {},
      selectedCharacters: [doc],
      selectedWorld: world,
    });
    expect(leftPlayerPartyEff.char_doc).toBe("world_1_clinic");

    // Joining an NPC Party forces party location; deleting party reverts to default
    const npcPartyEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id, courier.id],
      startLocId: "world_1_hub",
      startInPartyIds: [],
      draftNpcParties: [
        {
          id: "np_1",
          member_ids: [doc.id, courier.id],
          location_id: "world_1_dock",
          leader_id: doc.id,
          name: "Dock Crew",
          shared_goal: "",
        },
      ],
      charLocationMap: {},
      selectedCharacters: [doc, courier],
      selectedWorld: world,
    });
    expect(npcPartyEff).toEqual({
      char_doc: "world_1_dock",
      char_courier: "world_1_dock",
    });
    const leftNpcPartyEff = resolveCharacterEffectiveLocations({
      selectedCharIds: [doc.id, courier.id],
      startLocId: "world_1_hub",
      startInPartyIds: [],
      draftNpcParties: [],
      charLocationMap: {},
      selectedCharacters: [doc, courier],
      selectedWorld: world,
    });
    expect(leftNpcPartyEff).toEqual({
      char_doc: "world_1_clinic",
      char_courier: "world_1_hub",
    });

    // Payload reflects defaults & overrides
    const payload = buildCreateCampaignPayload({
      worldId: world.id,
      worldName: world.name,
      selectedWorld: world,
      activePrefix: "Tales from",
      campaignName: "Clinic Run",
      selectableCharacters: [doc, courier],
      selectedCharIds: [doc.id, courier.id],
      startInPartyIds: [],
      draftNpcParties: [],
      availableSpawnLocations: world.locations,
      startLocId: "world_1_hub",
      charLocationMap: {},
      charRoutines: {},
      startFocus: "world",
      focusCharId: "",
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
    });
    expect("error" in payload).toBe(false);
    if (!("error" in payload)) {
      expect(payload.character_locations).toEqual({
        char_doc: "world_1_clinic",
        char_courier: "world_1_hub",
      });
    }

    // World switch prunes stale overrides cleanly
    const worldB = makeWorld("world_2");
    const reconciled = reconcileStateOnWorldChange({
      world: worldB,
      charLocationMap: { char_doc: "world_1_hub", char_courier: "world_2_hub" },
      draftNpcParties: [],
      characters: [doc, courier],
    });
    expect(reconciled.charLocationMap).toEqual({ char_courier: "world_2_hub" });

    // Step 4 opening focus downgrades cleanly to "world" when all characters default off-screen
    const focusRes = reconcileOpeningFocus({
      currentFocus: "character",
      currentFocusCharId: doc.id,
      coLocatedCharacters: [],
    });
    expect(focusRes).toEqual({ startFocus: "world", focusCharId: "" });
  });

  it("renders Default badge in NewCampaignSoloRow and Step 3 NewCampaignModal only when on default", () => {
    const world = makeWorld("world_1");
    const doc = makeCharacter({
      id: "char_doc",
      name: "Doc Mira",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const charStarts = world.locations.filter((l) => l.is_character_starting_location);

    const defaultHtml = renderToStaticMarkup(
      <NewCampaignSoloRow
        character={doc}
        selectedWorld={world}
        edges={[]}
        charLocationMap={{}}
        isRoutineOpen={false}
        isImportActive={false}
        suggestingKey={null}
        startLocId="world_1_hub"
        startingLoc={world.locations[0]}
        charStartingLocs={charStarts}
        availableSpawnLocations={world.locations}
        nonSecretReachableIds={new Set(world.locations.map((l) => l.id))}
        canConfigureStartingRoutines={true}
        isSubmitting={false}
        step3CopySources={[]}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onSetActiveImportKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );
    expect(defaultHtml).toContain(">Default<");
    expect(defaultHtml).toContain('value="world_1_clinic" selected');

    const overriddenHtml = renderToStaticMarkup(
      <NewCampaignSoloRow
        character={doc}
        selectedWorld={world}
        edges={[]}
        charLocationMap={{ char_doc: "world_1_hub" }}
        isRoutineOpen={false}
        isImportActive={false}
        suggestingKey={null}
        startLocId="world_1_hub"
        startingLoc={world.locations[0]}
        charStartingLocs={charStarts}
        availableSpawnLocations={world.locations}
        nonSecretReachableIds={new Set(world.locations.map((l) => l.id))}
        canConfigureStartingRoutines={true}
        isSubmitting={false}
        step3CopySources={[]}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onSetActiveImportKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );
    expect(overriddenHtml).not.toContain(">Default<");
    expect(overriddenHtml).toContain('value="world_1_hub" selected');

    const modalStep3Html = renderToStaticMarkup(
      <NewCampaignModal
        worlds={[world]}
        characters={[doc]}
        personas={[PERSONA]}
        initialStep={3}
        initialWorldId={world.id}
        initialCharacterId={doc.id}
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(modalStep3Html).toContain("Doc Mira");
    expect(modalStep3Html).toContain(">Default<");

    const standaloneChar = makeCharacter({
      id: "char_solo",
      name: "Nomad",
      world_id: null,
      default_starting_location_id: "world_1_clinic",
    });
    const soloStep3Html = renderToStaticMarkup(
      <NewCampaignModal
        worlds={[world]}
        characters={[standaloneChar]}
        personas={[PERSONA]}
        initialStep={3}
        initialWorldId={world.id}
        initialCharacterId={standaloneChar.id}
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(soloStep3Html).toContain("Nomad");
    expect(soloStep3Html).not.toContain(">Default<");
  });

  it("renders CharacterBaseTab dropdown, empty-world guidance, and readOnly stale-location fallback", () => {
    const worldWithSpawns = makeWorld("world_1");
    const worldNoSpawns = makeWorld("world_empty");
    worldNoSpawns.locations = worldNoSpawns.locations.map((l) => ({
      ...l,
      is_character_starting_location: false,
    }));

    const populatedHtml = renderToStaticMarkup(
      <CharacterBaseTab
        data={{
          name: "Doc Mira",
          tagline: "Medic",
          world_id: "world_1",
          default_starting_location_id: "world_1_clinic",
        }}
        worlds={[worldWithSpawns]}
      />
    );
    expect(populatedHtml).toContain("Default Starting Location");
    expect(populatedHtml).toContain("Back Clinic");
    expect(populatedHtml).toContain('value="world_1_clinic" selected');

    const standaloneHtml = renderToStaticMarkup(
      <CharacterBaseTab
        data={{ name: "Nomad", tagline: "Drifter", world_id: null }}
        worlds={[worldWithSpawns]}
      />
    );
    expect(standaloneHtml).toContain("Link a Home World above to assign a default starting location.");

    const noSpawnsHtml = renderToStaticMarkup(
      <CharacterBaseTab
        data={{ name: "Doc Mira", tagline: "Medic", world_id: "world_empty" }}
        worlds={[worldNoSpawns]}
      />
    );
    expect(noSpawnsHtml).toContain("No Character Starting Locations flagged on this world yet");

    const staleReadOnlyHtml = renderToStaticMarkup(
      <CharacterBaseTab
        readOnly={true}
        data={{
          name: "Doc Mira",
          tagline: "Medic",
          world_id: "world_1",
          default_starting_location_id: "deleted_loc_999",
        }}
        worlds={[worldWithSpawns]}
      />
    );
    expect(staleReadOnlyHtml).toContain("Previous / removed location");

    const staleEditableHtml = renderToStaticMarkup(
      <CharacterBaseTab
        readOnly={false}
        data={{
          name: "Doc Mira",
          tagline: "Medic",
          world_id: "world_1",
          default_starting_location_id: "deleted_loc_999",
        }}
        worlds={[worldWithSpawns]}
      />
    );
    expect(staleEditableHtml).toContain("Previously assigned starting location is no longer available");
    expect(staleEditableHtml).toContain('value="" selected');
  });

  it("labels (Character Default) in AddCampaignCharacterModal only when reachable and world matches", () => {
    const world = makeWorld("world_1", "Sector 9", [
      {
        id: "world_1_secret",
        world_id: "world_1",
        name: "Hidden Lab",
        summary: "Secret",
        description: "Concealed.",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: true,
        is_hub: false,
      },
    ]);
    const doc = makeCharacter({
      id: "char_doc",
      name: "Doc Mira",
      world_id: "world_1",
      default_starting_location_id: "world_1_clinic",
    });
    const secretChar = makeCharacter({
      id: "char_secret",
      name: "Ghost",
      world_id: "world_1",
      default_starting_location_id: "world_1_secret",
    });
    const oldForkChar = makeCharacter({
      id: "char_fork",
      name: "Forked Doc",
      world_id: "world_newer_fork",
      default_starting_location_id: "world_1_clinic",
    });

    const bundle = {
      campaign: {
        id: "camp_1",
        name: "Test",
        world_id: "world_1",
        character_id: "char_other",
        persona_id: "pers_1",
        created_at: "2026-12-10T00:00:00Z",
      },
      world,
      character: doc,
      character_records: {},
      character_states: {},
      active_location: world.locations[0],
      visible_locations: world.locations,
      visible_edges: [
        {
          id: "e1",
          world_id: "world_1",
          from_location_id: "world_1_hub",
          to_location_id: "world_1_clinic",
          direction_label: "East",
          compass_direction: "E",
          distance_meters: 20,
          is_secret: false,
        },
      ],
      all_turns: [],
      branch_turns: [],
      current_world_snapshot: null,
      current_character_state: null,
      current_persona_state: null,
      lore_nodes: [],
    } as unknown as CampaignStateBundle;

    const reachableHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen={true}
        bundle={bundle}
        allCharacters={[doc]}
        worlds={[world]}
        branchTurns={[]}
        initialCharacterId={doc.id}
        onClose={() => {}}
        onSubmit={async () => {}}
      />
    );
    expect(reachableHtml).toContain("Back Clinic (Character Default)");
    expect(reachableHtml).toContain('value="world_1_hub" selected');

    // Secret unreachable location is never leaked in Player Mode
    const secretHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen={true}
        bundle={bundle}
        allCharacters={[secretChar]}
        worlds={[world]}
        branchTurns={[]}
        initialCharacterId={secretChar.id}
        onClose={() => {}}
        onSubmit={async () => {}}
      />
    );
    expect(secretHtml).not.toContain("Hidden Lab");
    expect(secretHtml).not.toContain("(Character Default)");

    // Mismatched CoW world fork omits (Character Default)
    const forkHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen={true}
        bundle={bundle}
        allCharacters={[oldForkChar]}
        worlds={[world]}
        branchTurns={[]}
        initialCharacterId={oldForkChar.id}
        onClose={() => {}}
        onSubmit={async () => {}}
      />
    );
    expect(forkHtml).not.toContain("(Character Default)");
  });

  it("groups referencing characters and renders inline note in LocationInspectorForm editor mode only", () => {
    const world = makeWorld("world_1");
    const characters = [
      makeCharacter({
        id: "c1",
        name: "Zara",
        world_id: "world_1",
        default_starting_location_id: "world_1_clinic",
      }),
      makeCharacter({
        id: "c2",
        name: "Aria",
        world_id: "world_1",
        default_starting_location_id: "world_1_clinic",
      }),
      makeCharacter({
        id: "c3",
        name: "Deleted",
        world_id: "world_1",
        default_starting_location_id: "world_1_clinic",
        pending_deletion: true,
      }),
      makeCharacter({
        id: "c4",
        name: "OtherWorld",
        world_id: "world_2",
        default_starting_location_id: "world_1_clinic",
      }),
    ];
    const map = buildDefaultStartingCharsByLocationId(characters, "world_1");
    expect(map).toEqual({ world_1_clinic: ["Aria", "Zara"] });

    const noopWand = {
      isBusy: false,
      error: null,
      clearError: () => {},
      trigger: async () => {},
    } as unknown as Parameters<typeof LocationInspectorForm>[0]["summaryWand"];

    const editorHtml = renderToStaticMarkup(
      <LocationInspectorForm
        mode="editor"
        unlockLore={false}
        selectedLocation={world.locations[1]}
        containers={[]}
        allLocations={world.locations}
        allEdges={[]}
        dynamicPortalIds={new Set()}
        consistencyReport={null}
        coLocatedPartyNpcs={[]}
        isMutatingLocked={false}
        isLocStructuralLocked={false}
        isLocNarrativeLocked={false}
        isLocationSavedInDb={true}
        isSecretOnlyCharStart={false}
        usedIconKeys={[]}
        worldMedia={[]}
        defaultStartingChars={map[world.locations[1].id]}
        isOverriding={false}
        summaryWand={noopWand}
        descriptionWand={noopWand}
        tagsWand={noopWand}
        onClose={() => {}}
        onPatchLocation={() => {}}
        onResetCoordinates={() => {}}
        onOpenLightbox={() => {}}
        footer={null}
      />
    );
    expect(editorHtml).toContain("Default starting location for:");
    expect(editorHtml).toContain("Aria, Zara");

    const campaignHtml = renderToStaticMarkup(
      <LocationInspectorForm
        mode="campaign"
        unlockLore={false}
        selectedLocation={world.locations[1]}
        containers={[]}
        allLocations={world.locations}
        allEdges={[]}
        dynamicPortalIds={new Set()}
        consistencyReport={null}
        coLocatedPartyNpcs={[]}
        isMutatingLocked={true}
        isLocStructuralLocked={true}
        isLocNarrativeLocked={true}
        isLocationSavedInDb={true}
        isSecretOnlyCharStart={false}
        usedIconKeys={[]}
        worldMedia={[]}
        defaultStartingChars={map[world.locations[1].id]}
        isOverriding={false}
        summaryWand={noopWand}
        descriptionWand={noopWand}
        tagsWand={noopWand}
        onClose={() => {}}
        onPatchLocation={() => {}}
        onResetCoordinates={() => {}}
        onOpenLightbox={() => {}}
        footer={null}
      />
    );
    expect(campaignHtml).not.toContain("Default starting location for:");
  });
});
