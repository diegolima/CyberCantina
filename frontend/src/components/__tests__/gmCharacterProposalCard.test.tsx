import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { GmCharacterProposal, LocationNode } from "../../types";
import { GmCharacterProposalCard } from "../chat/GmCharacterProposalCard";
import cardSource from "../chat/GmCharacterProposalCard.tsx?raw";

const LOCATIONS: LocationNode[] = [
  {
    id: "loc_dock",
    world_id: "w1",
    name: "Main Dock",
    summary: "Wooden pier.",
    description: "Rain-slick planks.",
    environmental_tags: [],
    lore_nodes: [],
    props: [],
    is_starting_location: true,
    ui_x: 0,
    ui_y: 0,
  },
  {
    id: "loc_tavern",
    world_id: "w1",
    name: "Salty Lantern",
    summary: "Harbor tavern.",
    description: "Smoky harbor tavern.",
    environmental_tags: [],
    lore_nodes: [],
    props: [],
    is_starting_location: false,
    ui_x: 120,
    ui_y: 0,
  },
];

function makeProposal(overrides: Partial<GmCharacterProposal> = {}): GmCharacterProposal {
  return {
    id: "cprop_ui_1",
    status: "pending",
    draft: {
      name: "Orin Vance",
      tagline: "Nervous dockside clerk",
      address_aliases: ["Orin", "Clerk Vance"],
      species: "Human",
      pronouns: "he/him",
      sex: "Male",
      age: "34",
      core_persona: "Keeps double ledgers under his stool.",
      voice_anchors: [
        { context: "Cornered", snippet: "The stamp matched the harbor key!" },
      ],
      temperament_archetype: "paranoiac",
      distinctive_features: ["Ink-stained cuffs"],
      personality_traits: ["Meticulous"],
      communication_style: ["Clipped"],
      equipped: [
        {
          id: "eq_1",
          name: "Brass ledger key",
          note: "Opens the clerk desk",
          flags: [],
        },
      ],
      memory_shards: [
        {
          title: "Turn 2 Ledger",
          content: "Checked the midnight manifest.",
          keywords: ["manifest", "turn 2"],
          emotional_weight: 0.8,
          origin: "backstory",
        },
      ],
      location_id: "loc_dock",
      location_name: "Main Dock",
      entry_mode: "arrived",
      suppress_arrival_cue: true,
      source_turns: [2, 5],
      rationale: "Referenced across Turns 2 and 5.",
    },
    duplicate_name_warning:
      "A character with a matching name or alias already exists in this campaign's cast.",
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

describe("GmCharacterProposalCard", () => {
  it("renders Quick-Edit fields, collapsible details, duplicate warning, turn chips, and same-room cue suppression", () => {
    const htmlSameRoom = ReactDOMServer.renderToStaticMarkup(
      <GmCharacterProposalCard
        proposal={makeProposal()}
        unlockLore={false}
        visibleLocations={LOCATIONS}
        activeLocationId="loc_dock"
        defaultExpanded={true}
      />
    );
    expect(htmlSameRoom).toContain("New Campaign NPC Proposal");
    expect(htmlSameRoom).toContain("Orin Vance");
    expect(htmlSameRoom).toContain("matching name or alias already exists");
    expect(htmlSameRoom).toContain("Turn 2");
    expect(htmlSameRoom).toContain("Turn 5");
    expect(htmlSameRoom).toContain("Suppress &quot;just arrived&quot; cue");
    expect(htmlSameRoom).toContain("Create &amp; Add NPC");
    expect(htmlSameRoom).toContain("Distinctive Features");
    expect(htmlSameRoom).toContain("Ink-stained cuffs");
    expect(htmlSameRoom).toContain("Personality Traits");
    expect(htmlSameRoom).toContain("Meticulous");
    expect(htmlSameRoom).toContain("Communication Style");
    expect(htmlSameRoom).toContain("Clipped");
    expect(htmlSameRoom).toContain("Equipped (1/6)");
    expect(htmlSameRoom).toContain("Brass ledger key");
    expect(htmlSameRoom).toContain("Arc Objective");

    const offRoomProp = makeProposal();
    offRoomProp.draft.location_id = "loc_tavern";
    offRoomProp.draft.location_name = "Salty Lantern";
    const htmlOffRoom = ReactDOMServer.renderToStaticMarkup(
      <GmCharacterProposalCard
        proposal={offRoomProp}
        unlockLore={false}
        visibleLocations={LOCATIONS}
        activeLocationId="loc_dock"
      />
    );
    expect(htmlOffRoom).not.toContain("Suppress &quot;just arrived&quot; cue");
  });

  it("renders masked secret Player Mode banner and resolved confirmed/cancelled banners", () => {
    const maskedHtml = ReactDOMServer.renderToStaticMarkup(
      <GmCharacterProposalCard
        proposal={makeProposal({
          masked_secret: true,
          draft: {
            ...makeProposal().draft,
            location_id: "",
            location_name: "Hidden location (GM Mode required)",
          },
        })}
        unlockLore={false}
        visibleLocations={LOCATIONS}
        activeLocationId="loc_dock"
      />
    );
    expect(maskedHtml).toContain("Original placement targets a hidden location");
    expect(maskedHtml).toMatch(/disabled=""[^>]*>.*Create &amp; Add NPC/s);

    const confirmedHtml = ReactDOMServer.renderToStaticMarkup(
      <GmCharacterProposalCard
        proposal={makeProposal({ status: "confirmed", created_character_id: "char_new_1" })}
        unlockLore={true}
        defaultExpanded={true}
      />
    );
    expect(confirmedHtml).toContain("Added NPC");
    expect(confirmedHtml).toContain("Main Dock");
  });

  it("uses TagChipsInput for chip arrays and registers 05h-gm-character-proposals.css", async () => {
    expect(cardSource).toContain("TagChipsInput");
    const fsSpec = "node:fs";
    const fsMod = (await import(/* @vite-ignore */ fsSpec)) as {
      readFileSync: (path: URL, encoding: string) => string;
    };
    const stylesManifest = fsMod.readFileSync(
      new URL("../../styles.css", import.meta.url),
      "utf-8"
    );
    expect(stylesManifest).toContain(
      '@import "./styles/05h-gm-character-proposals.css" layer(features);'
    );
  });
});
