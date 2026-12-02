import React from "react";
import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { CharacterRecord, PersonaRecord, WorldRecord } from "../../types";
import { ExportBundleModal } from "../ExportBundleModal";
import { HomeEntityPickerModal } from "../HomeEntityPickerModal";
import { NewCampaignModal } from "../NewCampaignModal";
import { CharacterWorldBadge } from "../shared/CharacterWorldBadge";
import { WorldFilterSelect } from "../shared/WorldFilterSelect";

function makeWorld(overrides: Partial<WorldRecord> = {}): WorldRecord {
  const id = overrides.id ?? "world_1";
  return {
    id,
    name: overrides.name ?? "The Green Lie",
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Rain-slick megacity.",
      tech_or_magic_rules: "Cyberware.",
      starting_timestamp: "2094-11-14 20:00",
    },
    containers: [],
    locations: [
      {
        id: `${id}_loc_1`,
        world_id: id,
        name: "Main Floor",
        summary: "Dim bar",
        description: "Neon bar",
        environmental_tags: [],
        is_starting_location: true,
        is_hub: true,
        starting_message: "Rain taps against the glass.",
      },
    ],
    edges: [],
    lore_nodes: [],
    media: [],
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
    physical_appearance: "Tall.",
    core_persona: "Composed.",
    initial_message: "What'll it be?",
    character_bio: "Runs the clinic.",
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
    equipped: [],
    inventory: [],
    portraits: {},
    gallery: [],
    tags: overrides.tags ?? [],
    creator: "test",
    creator_notes: "",
    pending_deletion: false,
    version: 1,
    created_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

function makePersona(): PersonaRecord {
  return {
    id: "pers_1",
    owner_id: "user_1",
    name: "Kael",
    tagline: "Courier",
    age_is_secret: false,
    persona_bio: "Fast.",
    equipped: [],
    inventory: [],
    lore_entries: [],
    gallery: [],
    created_at: "2026-11-19T18:24:42Z",
    updated_at: "2026-11-19T18:24:42Z",
  };
}

describe("Character world badges & filtering UI", () => {
  it("renders CharacterWorldBadge as a button with aria-pressed and stops click propagation", () => {
    const onToggle = vi.fn();
    const element = CharacterWorldBadge({
      worldId: "world_1",
      worldName: "The Green Lie",
      active: true,
      onToggle,
    }) as React.ReactElement<{
      type: string;
      "aria-pressed": boolean;
      onClick: (e: { stopPropagation: () => void }) => void;
    }>;

    const html = ReactDOMServer.renderToStaticMarkup(element);
    expect(html).toContain('type="button"');
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain("character-world-badge is-active");
    expect(html).toContain("The Green Lie");

    const stopPropagation = vi.fn();
    element.props.onClick({ stopPropagation });
    expect(stopPropagation).toHaveBeenCalledTimes(1);
    expect(onToggle).toHaveBeenCalledWith("world_1");
  });

  it("hides WorldFilterSelect when no character has an active world association", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <WorldFilterSelect
        value=""
        options={{ hasAnyWorldAssociation: false, worlds: [], standaloneCount: 2 }}
        onChange={() => {}}
      />
    );
    expect(html).toBe("");
  });

  it("renders world badges in HomeEntityPickerModal even when tags is empty and outside slice(0, 4)", () => {
    const world = makeWorld({ id: "w_green", name: "The Green Lie" });
    const charNoTags = makeCharacter({
      id: "c_notags",
      name: "Vesper",
      world_id: "w_green",
      tags: [],
    });
    const charManyTags = makeCharacter({
      id: "c_manytags",
      name: "Yulia",
      world_id: "w_green",
      tags: ["t1", "t2", "t3", "t4", "t5"],
    });
    const charStandalone = makeCharacter({
      id: "c_solo",
      name: "Drifter",
      world_id: null,
      tags: ["nomad"],
    });

    const html = ReactDOMServer.renderToStaticMarkup(
      <HomeEntityPickerModal
        category="characters"
        personas={[]}
        characters={[charNoTags, charManyTags, charStandalone]}
        worlds={[world]}
        campaigns={[]}
        onClose={() => {}}
        onSelectCampaign={() => {}}
        onSelectCharacter={() => {}}
        onSelectWorld={() => {}}
        onSelectPersona={() => {}}
        onNewClick={() => {}}
      />
    );

    expect(html).toContain('aria-label="Filter characters by world"');
    expect(html).toContain("The Green Lie (2)");
    expect(html).toContain("Standalone (1)");
    expect(html).toContain("Search characters, tags, or worlds...");
    // World badge renders on both w_green characters (even with tags: [] and 5 tags)
    const badgeMatches = html.match(/character-world-badge-label">The Green Lie</g) ?? [];
    expect(badgeMatches).toHaveLength(2);
    // Regular tags keep slice(0, 4) and stay non-button spans
    expect(html).toContain('<span class="tag-chip">#t4</span>');
    expect(html).not.toContain("#t5");
    expect(html).toContain('<span class="tag-chip">#nomad</span>');
  });

  it("omits WorldFilterSelect in HomeEntityPickerModal when all characters are standalone", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <HomeEntityPickerModal
        category="characters"
        personas={[]}
        characters={[makeCharacter({ id: "c_solo", name: "Solo", world_id: null })]}
        worlds={[makeWorld({ id: "w_unused", name: "Unused" })]}
        campaigns={[]}
        onClose={() => {}}
        onSelectCampaign={() => {}}
        onSelectCharacter={() => {}}
        onSelectWorld={() => {}}
        onSelectPersona={() => {}}
        onNewClick={() => {}}
      />
    );

    expect(html).not.toContain('aria-label="Filter characters by world"');
    expect(html).not.toContain("character-world-badge");
  });

  it("renders NewCampaignModal Step 2 sorted by Step 1 world, excluding pending_deletion worlds", () => {
    const worldSelected = makeWorld({ id: "w_sel", name: "Selected World" });
    const worldOther = makeWorld({ id: "w_other", name: "Other World" });
    const worldArchived = makeWorld({
      id: "w_arch",
      name: "Archived World",
      pending_deletion: true,
    });

    const charOther = makeCharacter({
      id: "c_other",
      name: "Other Resident",
      world_id: "w_other",
    });
    const charSelected = makeCharacter({
      id: "c_sel",
      name: "Selected Resident",
      world_id: "w_sel",
    });
    const charArchived = makeCharacter({
      id: "c_arch",
      name: "Archived Linked",
      world_id: "w_arch",
    });

    const html = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignModal
        worlds={[worldOther, worldSelected, worldArchived]}
        characters={[charOther, charSelected, charArchived]}
        personas={[makePersona()]}
        initialStep={2}
        initialWorldId="w_sel"
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );

    expect(html).toContain('aria-label="Filter characters by world"');
    expect(html).toContain("Selected World (Selected) (1)");
    expect(html).toContain("Other World (1)");
    expect(html).not.toContain("Archived World");
    expect(html).toContain("Standalone (1)");
    // Selected Resident sorts ahead of Other Resident
    expect(html.indexOf("Selected Resident")).toBeLessThan(
      html.indexOf("Other Resident")
    );
  });

  it("renders WorldFilterSelect and world badges in ExportBundleModal, omitting pending_deletion worlds", () => {
    const world = makeWorld({ id: "w1", name: "Neo-Kyoto" });
    const archivedWorld = makeWorld({
      id: "w_arch",
      name: "Archived World",
      pending_deletion: true,
    });
    const char1 = makeCharacter({
      id: "c1",
      name: "Kael Vex",
      world_id: "w1",
      tags: ["runner"],
    });
    const char2 = makeCharacter({
      id: "c2",
      name: "Solo",
      world_id: null,
      tags: [],
    });
    const charArchived = makeCharacter({
      id: "c3",
      name: "Archived Linked",
      world_id: "w_arch",
      tags: [],
    });

    const html = ReactDOMServer.renderToStaticMarkup(
      <ExportBundleModal
        characters={[char1, char2, charArchived]}
        worlds={[world, archivedWorld]}
        personas={[]}
        onClose={() => {}}
      />
    );

    expect(html).toContain('placeholder="Search name, tag, or world..."');
    expect(html).toContain('aria-label="Filter characters by world"');
    expect(html).toContain("Neo-Kyoto (1)");
    expect(html).toContain("Standalone (2)");
    expect(html).toContain('character-world-badge-label">Neo-Kyoto<');
    expect(html).not.toContain('character-world-badge-label">Archived World<');
  });

  it("omits pending_deletion worlds from HomeEntityPickerModal character badges and dropdown", () => {
    const activeWorld = makeWorld({ id: "w_act", name: "Active World" });
    const archivedWorld = makeWorld({
      id: "w_old",
      name: "Archived World",
      pending_deletion: true,
    });
    const c1 = makeCharacter({
      id: "c1",
      name: "Active Resident",
      world_id: "w_act",
    });
    const c2 = makeCharacter({
      id: "c2",
      name: "Archived Resident",
      world_id: "w_old",
    });

    const html = ReactDOMServer.renderToStaticMarkup(
      <HomeEntityPickerModal
        category="characters"
        personas={[]}
        characters={[c1, c2]}
        worlds={[activeWorld, archivedWorld]}
        campaigns={[]}
        onClose={() => {}}
        onSelectCampaign={() => {}}
        onSelectCharacter={() => {}}
        onSelectWorld={() => {}}
        onSelectPersona={() => {}}
        onNewClick={() => {}}
      />
    );

    expect(html).toContain("Active World (1)");
    expect(html).toContain("Standalone (1)");
    expect(html).not.toContain("Archived World");
  });
});
