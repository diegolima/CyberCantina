import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  ItemInstance,
  LocationEdge,
  LocationNode,
  PersonaRecord,
} from "../../types";
import { computeBundleMapPresence } from "../../utils/mapPresence";
import { CharacterBaseTab } from "../character/CharacterBaseTab";
import { CharacterInventoryTab } from "../character/CharacterInventoryTab";
import { CharacterMemoriesTab } from "../character/CharacterMemoriesTab";
import { buildCampaignCharacterEntries } from "../world/codexCastHelpers";
import { ActorDisclosuresCard } from "../world/codexCharacter/ActorDisclosuresCard";
import { CodexCharacterLoreSection } from "../world/codexCharacter/CodexCharacterLoreSection";
import { CodexDossierHeader } from "../world/codexCharacter/CodexDossierHeader";

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: "char_viktor",
    name: "Viktor Vance",
    tagline: "Smuggler of quiet harbors",
    character_bio: "Former dockmaster.",
    physical_appearance: "Weathered coat",
    species: "Human",
    sex: "Male",
    pronouns: "he/him",
    age: "42",
    age_is_secret: true,
    core_persona: "Guarded dockmaster turned smuggler.",
    initial_message: "What are you buying?",
    creator: "test",
    creator_notes: "",
    tags: ["smuggler"],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm & Composed",
      valence: 0.2,
      arousal: 0.2,
      core_drive: "protect his route",
      core_fear: "betrayal",
      default_want: "close the deal",
      default_plan: "keep watch",
    },
    memory_shards: [],
    lore_entries: [
      {
        id: "lore_pub",
        title: "Dockmaster Past",
        content: "Used to run Pier 4.",
        trigger_keywords: ["pier"],
        is_secret: false,
      },
      {
        id: "lore_sec",
        title: "Vault Cipher",
        content: "Carries the red wax seal.",
        trigger_keywords: ["cipher"],
        is_secret: true,
      },
    ],
    version: 1,
    portraits: {},
    gallery: [],
    created_at: "",
    ...overrides,
  };
}

function makeState(overrides: Partial<CharacterStateSnapshot> = {}): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: "char_nyx",
    current_location_id: "loc_cantina",
    mood_label: "alert",
    valence: 0,
    arousal: 0.4,
    active_want: "watch the booth",
    active_plan: "stay put",
    relationship_notes: {},
    inventory: [],
    unlocked_persona_keys: [],
    ...overrides,
  };
}

const PERSONA: PersonaRecord = {
  id: "persona_1",
  owner_id: "owner_1",
  name: "Kaelen Rook",
  species: "Human",
  pronouns: "he/him",
  age: "31",
  age_is_secret: true,
  tagline: "Courier",
  persona_bio: "Travels light.",
  physical_appearance: "Slate jacket",
  tags: [],
  equipped: [],
  inventory: [],
  lore_entries: [],
  created_at: "",
  updated_at: "",
};

describe("Unified actors, fog-of-war & pairwise disclosures UI", () => {
  it("gates secret age and secret lore entries in Codex views until disclosed or in GM Mode", () => {
    const viktor = makeCharacter();

    const headerLocked = ReactDOMServer.renderToStaticMarkup(
      <CodexDossierHeader
        kind="character"
        character={viktor}
        isCampaignMode
        unlockLore={false}
        activePovActorId="char_persona_1"
        activePovDisclosures={{}}
      />
    );
    expect(headerLocked).not.toContain("Age: 42");

    const headerDisclosed = ReactDOMServer.renderToStaticMarkup(
      <CodexDossierHeader
        kind="character"
        character={viktor}
        isCampaignMode
        unlockLore={false}
        activePovActorId="char_persona_1"
        activePovDisclosures={{ char_viktor: ["age"] }}
      />
    );
    expect(headerDisclosed).toContain("Age: 42");

    const headerGm = ReactDOMServer.renderToStaticMarkup(
      <CodexDossierHeader
        kind="character"
        character={viktor}
        isCampaignMode
        unlockLore
        activePovActorId="char_persona_1"
        activePovDisclosures={{}}
      />
    );
    expect(headerGm).toContain("Age: 42");

    const loreLocked = ReactDOMServer.renderToStaticMarkup(
      <CodexCharacterLoreSection
        subjectId="char_viktor"
        loreEntries={viktor.lore_entries}
        activePovActorId="char_persona_1"
        isCampaignMode
        unlockLore={false}
        activePovDisclosures={{}}
      />
    );
    expect(loreLocked).toContain("Dockmaster Past");
    expect(loreLocked).not.toContain("Vault Cipher");

    const loreDisclosed = ReactDOMServer.renderToStaticMarkup(
      <CodexCharacterLoreSection
        subjectId="char_viktor"
        loreEntries={viktor.lore_entries}
        activePovActorId="char_persona_1"
        isCampaignMode
        unlockLore={false}
        activePovDisclosures={{ char_viktor: ["lore_sec"] }}
      />
    );
    expect(loreDisclosed).toContain("Vault Cipher");
  });

  it("renders pairwise actor disclosures with mutual-secret gating vs GM omniscient mode", () => {
    const observerState = makeState({
      character_id: "char_nyx",
      actor_disclosures: {
        char_persona_1: ["secret_origin"],
        char_viktor: ["lore_shared", "lore_hidden"],
      },
      actor_disclosure_provenance: {
        "char_persona_1:secret_origin": {
          unlocked_at_turn_id: "t2",
          learned_from: "char_persona_1",
        },
        "char_viktor:lore_shared": {
          unlocked_at_turn_id: "t3",
          learned_from: "char_viktor",
        },
        "char_viktor:lore_hidden": {
          unlocked_at_turn_id: "t4",
          learned_from: "char_mara",
        },
      },
    });
    const viktor = makeCharacter({
      lore_entries: [
        {
          id: "lore_shared",
          title: "Smuggler Route",
          content: "Uses Dock 9.",
          trigger_keywords: [],
          is_secret: true,
        },
        {
          id: "lore_hidden",
          title: "Bribed Inspector",
          content: "Pays off Oren.",
          trigger_keywords: [],
          is_secret: true,
        },
      ],
    });
    const personaWithSecret: PersonaRecord = {
      ...PERSONA,
      lore_entries: [
        {
          id: "secret_origin",
          title: "False Identity",
          content: "Born in Sector 7.",
          trigger_keywords: [],
          is_secret: true,
        },
      ],
    };

    const playerModeHtml = ReactDOMServer.renderToStaticMarkup(
      <ActorDisclosuresCard
        state={observerState}
        characterNameMap={{
          char_persona_1: "Kaelen Rook",
          char_viktor: "Viktor Vance",
          char_mara: "Mara",
        }}
        personaSnapshot={personaWithSecret}
        activePovActorId="char_persona_1"
        personaCharacterId="char_persona_1"
        characterRecords={{ char_viktor: viktor }}
        characterStates={{
          char_persona_1: makeState({
            character_id: "char_persona_1",
            actor_disclosures: {
              char_viktor: ["lore_shared"],
            },
          }),
        }}
        unlockLore={false}
      />
    );
    expect(playerModeHtml).toContain("False Identity");
    expect(playerModeHtml).toContain("Smuggler Route");
    expect(playerModeHtml).not.toContain("Bribed Inspector");

    const gmModeHtml = ReactDOMServer.renderToStaticMarkup(
      <ActorDisclosuresCard
        state={observerState}
        characterNameMap={{
          char_persona_1: "Kaelen Rook",
          char_viktor: "Viktor Vance",
          char_mara: "Mara",
        }}
        personaSnapshot={personaWithSecret}
        activePovActorId="char_persona_1"
        personaCharacterId="char_persona_1"
        characterRecords={{ char_viktor: viktor }}
        characterStates={{}}
        unlockLore
      />
    );
    expect(gmModeHtml).toContain("Bribed Inspector");
    expect(gmModeHtml).toContain("Gossip");
  });

  it("isolates map edge discovery by active POV and excludes campaign_persona from cast entries", () => {
    const locA: LocationNode = {
      id: "loc_cantina",
      world_id: "w1",
      name: "Cantina",
      summary: "",
      description: "",
      environmental_tags: [],
      is_starting_location: true,
    };
    const locB: LocationNode = {
      id: "loc_vault",
      world_id: "w1",
      name: "Hidden Vault",
      summary: "",
      description: "",
      environmental_tags: [],
      is_starting_location: false,
    };
    const secretEdge: LocationEdge = {
      id: "edge_secret",
      world_id: "w1",
      from_location_id: "loc_cantina",
      to_location_id: "loc_vault",
      direction_label: "Trapdoor",
      distance_meters: 15,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: true,
    };
    const personaChar = makeCharacter({
      id: "char_persona_1",
      name: "Kaelen Rook",
      character_scope: "campaign_persona",
    });
    const viktor = makeCharacter({ id: "char_viktor", name: "Viktor Vance" });

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Test Campaign",
        world_id: "w1",
        persona_id: "persona_1",
        persona_character_id: "char_persona_1",
        active_pov_actor_id: "char_persona_1",
        character_id: "char_viktor",
        participant_character_ids: ["char_viktor"],
        created_at: "",
      },
      active_branch_turns: [],
      all_turn_nodes: [],
      current_character_state: null,
      active_location: locA,
      neighbor_locations: [],
      visible_locations: [locA, locB],
      visible_edges: [secretEdge],
      episodic_chunks: [],
      character_records: {
        char_persona_1: personaChar,
        char_viktor: viktor,
      },
      character_states: {
        char_persona_1: makeState({
          character_id: "char_persona_1",
          discovered_state: {
            visited_location_ids: ["loc_cantina"],
            visited_container_ids: [],
            revealed_lore_ids: [],
            revealed_edge_ids: [],
            revealed_prop_ids: [],
            met_character_ids: ["char_viktor"],
          },
        }),
        char_viktor: makeState({
          character_id: "char_viktor",
          current_location_id: "loc_vault",
          discovered_state: {
            visited_location_ids: ["loc_cantina", "loc_vault"],
            visited_container_ids: [],
            revealed_lore_ids: [],
            revealed_edge_ids: ["edge_secret"],
            revealed_prop_ids: [],
            met_character_ids: ["char_persona_1"],
          },
        }),
      },
      present_character_ids: [],
      current_world_snapshot: {
        turn_id: "t1",
        world_timestamp: "Day 1",
        active_location_id: "loc_cantina",
        scene_flags: [],
      },
    };

    const entries = buildCampaignCharacterEntries(bundle, viktor, [
      personaChar,
      viktor,
    ]);
    expect(entries.map((e) => e.record.id)).toEqual(["char_viktor"]);

    // Persona POV does NOT know edge_secret -> Viktor at loc_vault is hidden
    const personaPresence = computeBundleMapPresence(bundle);
    expect(personaPresence.visibleStationaryLocationByCharId.char_viktor).toBeUndefined();

    // Switching POV to Viktor uses Viktor's discovered_state -> secret edge is known
    const viktorPovPresence = computeBundleMapPresence({
      ...bundle,
      campaign: { ...bundle.campaign, active_pov_actor_id: "char_viktor" },
    });
    expect(viktorPovPresence.visibleEdges.map((e) => e.id)).toEqual(["edge_secret"]);
  });

  it("renders Character Inspector secret age, disclosable lore, and secret item controls", () => {
    const baseHtml = ReactDOMServer.renderToStaticMarkup(
      <CharacterBaseTab
        data={{
          name: "Viktor",
          tagline: "Smuggler",
          age: "42",
          age_is_secret: true,
        }}
        onChange={vi.fn()}
      />
    );
    expect(baseHtml).toContain("Age is concealed until disclosed in-game");

    const memoriesHtml = ReactDOMServer.renderToStaticMarkup(
      <CharacterMemoriesTab
        isActive
        memoryShards={[]}
        loreEntries={[
          {
            id: "lore_1",
            title: "Hidden Pact",
            content: "Sworn under oath.",
            trigger_keywords: ["pact"],
            is_secret: true,
          },
        ]}
        viewingHistory={false}
        markDirty={vi.fn()}
        setMemoryShards={vi.fn()}
        setLoreEntries={vi.fn()}
      />
    );
    expect(memoriesHtml).toContain("Disclosable Backstory &amp; Secrets (1)");
    expect(memoriesHtml).toContain("Hidden Pact");
    expect(memoriesHtml).toContain("Secret");

    const secretItem: ItemInstance = {
      id: "item_1",
      name: "Forged Passcode",
      note: "Encrypted token.",
      flags: [],
      is_secret: true,
      trigger_keywords: ["passcode"],
    };
    const invHtml = ReactDOMServer.renderToStaticMarkup(
      <CharacterInventoryTab
        isActive
        equipped={[]}
        setEquipped={vi.fn()}
        inventory={[secretItem]}
        setInventory={vi.fn()}
        worldId="w1"
        selectedWorldArtifacts={[]}
        selectedWorldArtifactTitleMap={new Map()}
        viewingHistory={false}
        markDirty={vi.fn()}
      />
    );
    expect(invHtml).toContain("Forged Passcode");
    expect(invHtml).toContain("Secret");
  });
});
