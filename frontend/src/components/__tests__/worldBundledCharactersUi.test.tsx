import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  WorldRecord,
} from "../../types";
import { NewCampaignModal } from "../NewCampaignModal";
import { NewCampaignReviewStep } from "../newCampaign/NewCampaignReviewStep";
import { buildCreateCampaignPayload } from "../newCampaign/newCampaignInitializers";
import { WorldInspectorModal } from "../world/WorldInspectorModal";
import {
  WorldCastQuickEditor,
  buildWorldCastQuickPayload,
} from "../world/WorldCastQuickEditor";
import { WorldCastTab } from "../world/WorldCastTab";
import {
  buildCampaignCharacterEntries,
  buildCodexMajorCharacterList,
} from "../world/codexHelpers";
import { CodexDossierHeader } from "../world/codexCharacter/CodexDossierHeader";

function makeWorld(bundled_cast_count = 2): WorldRecord {
  return {
    id: "world_1",
    name: "Kowloon Pier",
    global_rules: {
      genre: "Cyberpunk Noir",
      tone: "Gritty",
      setting_overview: "Rain-slicked docks.",
      tech_or_magic_rules: "Low-level cybernetics.",
      starting_timestamp: "2025-01-01 18:00",
    },
    locations: [
      {
        id: "loc_hub",
        world_id: "world_1",
        name: "Pier Hub",
        summary: "Main dock",
        description: "Lanterns sway above wet concrete.",
        environmental_tags: [],
        is_starting_location: true,
        is_visited: true,
        lore_nodes: [],
      },
      {
        id: "loc_stall",
        world_id: "world_1",
        name: "Noodle Stall",
        summary: "Steam and broth",
        description: "A cramped stall under neon.",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: true,
        is_visited: false,
        lore_nodes: [],
      },
    ],
    edges: [
      {
        id: "edge_1",
        world_id: "world_1",
        from_location_id: "loc_hub",
        to_location_id: "loc_stall",
        direction_label: "east",
        distance_meters: 25,
        speed_modifier: 1,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      },
    ],
    lore_nodes: [],
    bundled_cast_count,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function makeChar(
  id: string,
  name: string,
  character_scope: "library" | "world_bundled" = "library"
): CharacterRecord {
  return {
    id,
    name,
    tagline: character_scope === "world_bundled" ? "Noodle vendor" : "Investigator",
    core_persona: "Observant.",
    character_scope,
    address_aliases: character_scope === "world_bundled" ? ["vendor", "cook"] : [],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Neutral",
      valence: 0,
      arousal: 0,
      core_drive: "",
      core_fear: "",
      default_want: "",
      default_plan: "",
    },
    initial_message: "",
    tags: [],
    creator: "",
    creator_notes: "",
    portraits: {},
    gallery: [],
    memory_shards: [],
    version: 1,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function makeState(cid: string, locId: string): CharacterStateSnapshot {
  return {
    turn_id: "turn_0",
    character_id: cid,
    current_location_id: locId,
    mood_label: "Neutral",
    valence: 0,
    arousal: 0.2,
    active_want: "",
    active_plan: "",
    relationship_notes: {},
    equipped: [],
    inventory: [],
    physical_stance: "unspecified",
  };
}

describe("World-Bundled Secondary Characters UI", () => {
  it("renders spoiler-free Include world cast toggle and supports 0-library-character payload", () => {
    const worldWithCast = makeWorld(2);
    const html = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignModal
        worlds={[worldWithCast]}
        characters={[]}
        personas={[]}
        initialStep={2}
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(html).toContain("Include world cast (2 characters)");
    expect(html).toContain("Optional (world cast enabled)");
    expect(html).not.toContain("Please select at least one character");

    const zeroMainPayload = buildCreateCampaignPayload({
      worldId: worldWithCast.id,
      worldName: worldWithCast.name,
      selectedWorld: worldWithCast,
      activePrefix: "Tales from",
      campaignName: "Solo Kowloon",
      selectableCharacters: [],
      selectedCharIds: [],
      startInPartyIds: [],
      draftNpcParties: [],
      availableSpawnLocations: worldWithCast.locations,
      startLocId: "loc_hub",
      charLocationMap: {},
      charRoutines: {},
      startFocus: "character",
      focusCharId: "",
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
      includeWorldCast: true,
    });
    expect("error" in zeroMainPayload).toBe(false);
    if (!("error" in zeroMainPayload)) {
      expect(zeroMainPayload.character_id).toBeUndefined();
      expect(zeroMainPayload.character_ids).toEqual([]);
      expect(zeroMainPayload.start_focus).toBe("world");
      expect(zeroMainPayload.include_world_cast).toBe(true);
    }

    const blockedNoCast = buildCreateCampaignPayload({
      worldId: worldWithCast.id,
      worldName: worldWithCast.name,
      selectedWorld: worldWithCast,
      activePrefix: "Tales from",
      campaignName: "Empty",
      selectableCharacters: [],
      selectedCharIds: [],
      startInPartyIds: [],
      draftNpcParties: [],
      availableSpawnLocations: worldWithCast.locations,
      startLocId: "loc_hub",
      charLocationMap: {},
      charRoutines: {},
      startFocus: "world",
      focusCharId: "",
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
      includeWorldCast: false,
    });
    expect(blockedNoCast).toEqual({
      error: "Please select at least one character in Step 2.",
    });
  });

  it("gates Codex World Cast / Locals by met_character_ids and GM Mode on 0-lead campaigns", () => {
    const world = makeWorld(2);
    const metLocal = makeChar("local_met", "Old Jin", "world_bundled");
    const unmetLocal = makeChar("local_unmet", "Dock Foreman", "world_bundled");
    const campaign: CampaignRecord = {
      id: "camp_1",
      name: "Solo Pier",
      world_id: world.id,
      character_id: null,
      participant_character_ids: [metLocal.id, unmetLocal.id],
      world_settings: { describe_on_first_visit: true, unlock_lore: false },
      created_at: "2025-01-01T00:00:00Z",
    };
    const bundle: CampaignStateBundle = {
      campaign,
      active_location: world.locations[0],
      neighbor_locations: [],
      visible_locations: world.locations,
      visible_edges: world.edges,
      all_turn_nodes: [],
      active_branch_turns: [],
      episodic_chunks: [],
      current_world_snapshot: {
        turn_id: "turn_0",
        active_location_id: "loc_hub",
        scene_flags: [],
        world_timestamp: "2025-01-01 18:00",
        visited_location_ids: ["loc_hub"],
        met_character_ids: ["local_met"],
        revealed_lore_ids: [],
      },
      current_character_state: null,
      character_records: {
        [metLocal.id]: metLocal,
        [unmetLocal.id]: unmetLocal,
      },
      character_states: {
        [metLocal.id]: makeState(metLocal.id, "loc_hub"),
        [unmetLocal.id]: makeState(unmetLocal.id, "loc_stall"),
      },
      present_character_ids: ["local_met"],
    };

    const entries = buildCampaignCharacterEntries(bundle, null, [
      metLocal,
      unmetLocal,
    ]);
    const playerCodex = buildCodexMajorCharacterList(null, entries, "", {
      unlockLore: false,
    });
    expect(playerCodex.map((i) => i.id)).toEqual(["local_met"]);
    expect(playerCodex[0].group).toBe("world_bundled");

    const gmCodex = buildCodexMajorCharacterList(null, entries, "", {
      unlockLore: true,
    });
    expect(gmCodex.map((i) => i.id)).toEqual(["local_unmet", "local_met"]);
  });

  it("renders WorldInspectorModal Cast tab strictly in inspector mode plus quick editor and Copy to Library header", () => {
    const world = makeWorld(1);
    const local = makeChar("local_1", "Old Jin", "world_bundled");

    const inspectorHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldInspectorModal
        world={world}
        mode="inspector"
        initialTab="cast"
        onClose={() => {}}
        onSaved={() => {}}
      />
    );
    expect(inspectorHtml).toContain("Cast");
    expect(inspectorHtml).toContain("Add Supporting Character");

    const campaignHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldInspectorModal
        world={world}
        mode="campaign"
        onClose={() => {}}
        onSaved={() => {}}
      />
    );
    expect(campaignHtml).not.toContain("Add Supporting Character");

    const quickEditorHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldCastQuickEditor
        world={world}
        editingChar={local}
        saving={false}
        error={null}
        onCancel={() => {}}
        onSubmit={async () => {}}
        onOpenFullSheet={() => {}}
      />
    );
    expect(quickEditorHtml).toContain("Edit Cast Member: Old Jin");
    expect(quickEditorHtml).toContain("Open Full Character Sheet");
    expect(quickEditorHtml).toContain("Noodle Stall");

    const castTabHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldCastTab
        isActive
        mode="inspector"
        world={world}
        isDirty={false}
        onWorldMutated={() => {}}
      />
    );
    expect(castTabHtml).toContain("Copy from Library");

    const headerHtml = ReactDOMServer.renderToStaticMarkup(
      <CodexDossierHeader
        kind="character"
        character={local}
        isCampaignMode
        isPresent
      />
    );
    expect(headerHtml).toContain("World Local");
    expect(headerHtml).toContain("Copy to Library");

    const reviewZeroMainHtml = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignReviewStep
        startFocus="world"
        startingLoc={world.locations[0]}
        startLocId="loc_hub"
        hasWorldStartMsg={false}
        coLocatedCharacters={[]}
        focusedCharacter={null}
        effectiveNarrativeVoice="storyteller"
        recommendedNarrativeVoice="storyteller"
        showProsePreview
        coLocatedParties={[]}
        offScreenCharacters={[]}
        charById={new Map()}
        locById={new Map(world.locations.map((l) => [l.id, l]))}
        effectiveLocations={{}}
        selectedCharCount={0}
        worldBundledCastCount={2}
        includeWorldCast
        onSelectFocus={() => {}}
        onSelectFocusCharId={() => {}}
        onSelectNarrativeVoice={() => {}}
        onToggleProsePreview={() => {}}
      />
    );
    expect(reviewZeroMainHtml).toContain(
      "World Cast: 2 bundled characters (defaults hidden)"
    );
    expect(reviewZeroMainHtml).toContain("Requires a main library character lead");
    expect(reviewZeroMainHtml).toContain("world cast active at defaults");
  });

  it("buildWorldCastQuickPayload omits partial baseline_psyche and falls back blank taglines", () => {
    const world = makeWorld(1);
    const local = makeChar("local_1", "Old Jin", "world_bundled");

    const createPayload = buildWorldCastQuickPayload({
      worldName: world.name,
      editingChar: null,
      name: "  Rival Elena ",
      tagline: "   ",
      addressAliases: ["elena"],
      corePersona: "",
      voiceQuote: "Watch your step.",
      temperamentArchetype: "proud_rival",
      defaultStartingLocationId: "",
      defaultRoutine: null,
    });
    expect(createPayload.name).toBe("Rival Elena");
    expect(createPayload.tagline).toBe("Local of Kowloon Pier");
    expect(createPayload.core_persona).toBe("Rival Elena, local of Kowloon Pier.");
    expect(createPayload.temperament_archetype).toBe("proud_rival");
    expect("baseline_psyche" in createPayload).toBe(false);
    expect(createPayload.voice_anchors).toEqual([
      { context: "Signature Line", snippet: "Watch your step." },
    ]);

    const editPayload = buildWorldCastQuickPayload({
      worldName: world.name,
      editingChar: local,
      name: "Old Jin",
      tagline: "Soup Master",
      addressAliases: ["jin"],
      corePersona: "Still cooking.",
      voiceQuote: "",
      temperamentArchetype: "stoic",
      defaultStartingLocationId: "loc_hub",
      defaultRoutine: null,
    });
    expect(editPayload.temperament_archetype).toBe("stoic");
    expect("baseline_psyche" in editPayload).toBe(false);
    expect(editPayload.default_starting_location_id).toBe("loc_hub");

    const groupedWorld: WorldRecord = {
      ...world,
      containers: [
        {
          id: "c_pier",
          world_id: world.id,
          name: "Neon Pier",
          description: "",
          environmental_tags: [],
          depth: 1,
          parent_container_id: null,
        },
      ],
      locations: world.locations.map((l) =>
        l.id === "loc_hub" ? { ...l, container_id: "c_pier" } : l
      ),
    };
    const quickHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldCastQuickEditor
        world={groupedWorld}
        editingChar={null}
        saving={false}
        error={null}
        onCancel={() => {}}
        onSubmit={async () => {}}
      />
    );
    expect(quickHtml).toContain('<optgroup label="Neon Pier">');
    expect(quickHtml).toContain("Pier Hub (Start)");
  });
});
