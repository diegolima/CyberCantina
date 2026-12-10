import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  LocationNode,
  TurnNodeRecord,
  WorldRecord,
} from "../../types";
import { AddCampaignCharacterModal } from "../inspector/AddCampaignCharacterModal";
import { CharacterRow } from "../inspector/CharacterRow";
import { CodexCharacterDetail } from "../world/CodexCharacterDetail";

function makeWorld(id = "world_1", name = "Sector 9"): WorldRecord {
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
    locations: [],
    edges: [],
    lore_nodes: [],
    pending_deletion: false,
    created_at: "2026-12-03T12:00:00Z",
  };
}

function makeLocation(overrides: Partial<LocationNode> = {}): LocationNode {
  return {
    id: overrides.id ?? "loc_bar",
    world_id: "world_1",
    name: overrides.name ?? "Main Bar",
    summary: "Dive",
    description: "Humid air and amber neon.",
    environmental_tags: [],
    is_starting_location: overrides.is_starting_location ?? false,
    lore_nodes: [],
    ...overrides,
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: overrides.id ?? "char_primary",
    world_id: overrides.world_id === undefined ? "world_1" : overrides.world_id,
    version: 1,
    name: overrides.name ?? "Yulia Halim",
    tagline: overrides.tagline ?? "Fugitive courier",
    physical_appearance: "Worn coat",
    core_persona: "Guarded",
    initial_message: "Keep moving.",
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0,
      arousal: 0.4,
      core_drive: "Survive",
      core_fear: "Purge",
      default_want: "Locate the courier",
      default_plan: "Watch the rear door",
      default_objective: {
        summary: "Secure ledger backups",
        deadline_cue: "before dawn patrol",
      },
    },
    memory_shards: [],
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    created_at: "2026-12-03T12:00:00Z",
    ...overrides,
  };
}

function makeCharState(
  charId: string,
  locId: string,
  overrides: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "turn_3",
    character_id: charId,
    current_location_id: locId,
    mood_label: "Alert",
    valence: 0,
    arousal: 0.4,
    active_want: "Hold line",
    active_plan: "Scan exits",
    relationship_notes: {},
    inventory: [],
    ...overrides,
  };
}

function makeTurn(id: string, depth: number, locId: string): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: null,
    depth_index: depth,
    user_message: `Turn ${depth}`,
    actor_id: "char_primary",
    raw_prose: "Prose",
    cognition: {
      recall: "",
      feeling: "Alert",
      valence: 0,
      arousal: 0.4,
      want: "Hold line",
      plan: "Scan exits",
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 12,
        relevant_modifier: 0,
      },
    },
    recalled_items: [],
    character_state: makeCharState("char_primary", locId, { turn_id: id }),
    world_snapshot: {
      turn_id: id,
      active_location_id: locId,
      world_timestamp: "2094-11-14 20:30",
      campaign_elapsed_minutes: depth * 10,
      scene_flags: [],
      visited_location_ids: ["loc_bar"],
      visited_container_ids: [],
    },
    created_at: "2026-12-03T12:00:00Z",
  };
}

function makeBundle(opts: { unlockLore?: boolean; narrativeVoice?: "first_person" | "storyteller" } = {}): {
  bundle: CampaignStateBundle;
  turns: TurnNodeRecord[];
} {
  const locBar = makeLocation({ id: "loc_bar", name: "Main Bar", is_starting_location: true });
  const locAlley = makeLocation({ id: "loc_alley", name: "Cargo Alley" });
  const locVault = makeLocation({ id: "loc_vault", name: "Hidden Vault" });
  const openEdge: LocationEdge = {
    id: "edge_open",
    world_id: "world_1",
    from_location_id: "loc_bar",
    to_location_id: "loc_alley",
    direction_label: "Rear alley door",
    compass_direction: "S",
    distance_meters: 140,
    speed_modifier: 1.0,
    obstacles: [],
    is_secret: false,
    is_blocked: false,
  };
  const secretEdge: LocationEdge = {
    id: "edge_secret",
    world_id: "world_1",
    from_location_id: "loc_bar",
    to_location_id: "loc_vault",
    direction_label: "False bulkhead",
    compass_direction: "N",
    distance_meters: 70,
    speed_modifier: 1.0,
    obstacles: [],
    is_secret: true,
    is_blocked: false,
  };
  const turns = [
    makeTurn("turn_1", 1, "loc_bar"),
    makeTurn("turn_2", 2, "loc_alley"),
    makeTurn("turn_3", 3, "loc_bar"),
  ];
  const bundle: CampaignStateBundle = {
    campaign: {
      id: "camp_1",
      name: "Test Run",
      world_id: "world_1",
      character_id: "char_primary",
      participant_character_ids: ["char_primary"],
      active_leaf_turn_id: "turn_3",
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: opts.unlockLore ?? false,
        narrative_voice: opts.narrativeVoice ?? "storyteller",
      },
      created_at: "2026-12-03T12:00:00Z",
    },
    active_location: locBar,
    neighbor_locations: [],
    visible_locations: [locBar, locAlley, locVault],
    episodic_chunks: [],
    visible_edges: [openEdge, secretEdge],
    present_character_ids: ["char_primary"],
    character_states: {
      char_primary: makeCharState("char_primary", "loc_bar"),
    },
    current_character_state: makeCharState("char_primary", "loc_bar"),
    current_world_snapshot: {
      turn_id: "turn_3",
      active_location_id: "loc_bar",
      world_timestamp: "2094-11-14 20:30",
      campaign_elapsed_minutes: 30,
      scene_flags: [],
      visited_location_ids: ["loc_bar"],
      revealed_edge_ids: [],
    },
    active_branch_turns: turns,
    all_turn_nodes: turns,
  };
  return { bundle, turns };
}

describe("Mid-Campaign Add Character UI SSR contracts", () => {
  it("filters secret locations in Player Mode, defaults to campaign world, and renders same-room stay radios + POV note", () => {
    const { bundle, turns } = makeBundle({
      unlockLore: false,
      narrativeVoice: "first_person",
    });
    const world1 = makeWorld("world_1", "Sector 9");
    const world2 = makeWorld("world_2", "Outer Rim");
    const primary = makeCharacter({ id: "char_primary", name: "Yulia", world_id: "world_1" });
    const recruitW1 = makeCharacter({ id: "char_w1", name: "Soren", world_id: "world_1" });
    const recruitW2 = makeCharacter({ id: "char_w2", name: "Vex", world_id: "world_2" });

    const html = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen
        onClose={() => {}}
        bundle={bundle}
        allCharacters={[primary, recruitW1, recruitW2]}
        worlds={[world1, world2]}
        branchTurns={turns}
        initialCharacterId="char_w1"
        defaultCustomizeOpen
        onSubmit={async () => {}}
      />
    );

    // Defaults to campaign world -> Soren shown, Vex filtered out until switching to All worlds
    expect(html).toContain("Soren");
    expect(html).not.toContain("Vex");
    // Player Mode hides Hidden Vault behind unrevealed secret edge
    expect(html).toContain("Main Bar (Current location)");
    expect(html).toContain("Cargo Alley");
    expect(html).not.toContain("Hidden Vault");
    // Same-room radios + continuous stay count from turn 3 onward (1 turn)
    expect(html).toContain("Just arrived");
    expect(html).toContain("Already present in this scene");
    expect(html).toContain("Turn 3 onward");
    // First-person POV note matches Storyteller POV contract
    expect(html).toContain("First-person campaign");
    expect(html).toContain("Storyteller POV");
    // Pre-filled baseline_psyche objective in Customize Initial State & Route
    expect(html).toContain("Secure ledger backups");
    expect(html).toContain("before dawn patrol");
    // Same-room default hides off-screen movement plan checkbox
    expect(html).not.toContain("Assign off-screen movement plan");
  });

  it("allows secret locations in GM Mode and omits MovementPlanEditor until opt-in checked on off-screen placement", () => {
    const { bundle, turns } = makeBundle({ unlockLore: true });
    // Put starting active_location to an unreachable edge or check selectable locations;
    // since bundle defaults locationId to active_location, also test opt-in checkbox gating on off-screen bundle
    const offscreenBundle: CampaignStateBundle = {
      ...bundle,
      visible_locations: [bundle.visible_locations[1]], // Cargo Alley only -> defaultLocationId !== active_location
    };
    const recruit = makeCharacter({ id: "char_w1", name: "Soren", world_id: "world_1" });

    const htmlFullGm = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen
        onClose={() => {}}
        bundle={bundle}
        allCharacters={[recruit]}
        worlds={[makeWorld("world_1", "Sector 9")]}
        branchTurns={turns}
        initialCharacterId="char_w1"
        onSubmit={async () => {}}
      />
    );
    expect(htmlFullGm).toContain("Hidden Vault");

    const htmlOffscreenUnchecked = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen
        onClose={() => {}}
        bundle={offscreenBundle}
        allCharacters={[recruit]}
        worlds={[makeWorld("world_1", "Sector 9")]}
        branchTurns={turns}
        initialCharacterId="char_w1"
        defaultCustomizeOpen
        defaultAssignMovementPlan={false}
        onSubmit={async () => {}}
      />
    );
    expect(htmlOffscreenUnchecked).toContain("Assign off-screen movement plan");
    expect(htmlOffscreenUnchecked).not.toContain("Autonomous Solo Route");

    const htmlOffscreenChecked = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen
        onClose={() => {}}
        bundle={offscreenBundle}
        allCharacters={[recruit]}
        worlds={[makeWorld("world_1", "Sector 9")]}
        branchTurns={turns}
        initialCharacterId="char_w1"
        defaultCustomizeOpen
        defaultAssignMovementPlan
        onSubmit={async () => {}}
      />
    );
    expect(htmlOffscreenChecked).toContain("schedule-editor");
    expect(htmlOffscreenChecked).toContain("Pick route stops on the map");
    expect(htmlOffscreenChecked).toContain("<span>New</span>");
    expect(htmlOffscreenChecked).not.toContain("New Route on Map");
    expect(htmlOffscreenChecked).toContain("add-char-route-hint");
  });

  it("renders leaf undo-remove buttons on CharacterRow and CodexCharacterDetail strictly when canUndoRemove is true", () => {
    const recruit = makeCharacter({ id: "char_w1", name: "Soren" });
    const state = makeCharState("char_w1", "loc_bar");

    const rowWithUndo = renderToStaticMarkup(
      <CharacterRow
        character={recruit}
        state={state}
        isPresent
        canUndoRemove
        onUndoRemove={() => {}}
      />
    );
    expect(rowWithUndo).toContain("Added this turn");
    expect(rowWithUndo).toContain("Remove");

    const rowWithoutUndo = renderToStaticMarkup(
      <CharacterRow character={recruit} state={state} isPresent canUndoRemove={false} />
    );
    expect(rowWithoutUndo).not.toContain("char-row-undo-bar");

    const codexWithUndo = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="character"
        characterEntry={{
          record: recruit,
          state,
          isPrimary: false,
          isPresent: true,
        }}
        loreNodes={[]}
        onJumpToLore={() => {}}
        canUndoRemove
        onRemoveLeafAddedCharacter={() => {}}
      />
    );
    expect(codexWithUndo).toContain("Remove (added this turn)");

    const codexWithoutUndo = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="character"
        characterEntry={{
          record: recruit,
          state,
          isPrimary: false,
          isPresent: true,
        }}
        loreNodes={[]}
        onJumpToLore={() => {}}
        canUndoRemove={false}
      />
    );
    expect(codexWithoutUndo).not.toContain("Remove (added this turn)");
  });
});
