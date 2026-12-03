import { describe, expect, it } from "vitest";
import type {
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  TurnNodeRecord,
} from "../../types";
import { buildCampaignCharacterEntries } from "../../components/world/codexHelpers";
import {
  canUndoLeafAddedCharacter,
  computeContinuousStayInfo,
  getEligibleAddCharacters,
} from "../midCampaignCharacter";

function makeTurn(
  id: string,
  depth: number,
  activeLocationId: string,
  actorId = "char_primary"
): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: null,
    depth_index: depth,
    user_message: `Turn ${depth}`,
    actor_id: actorId,
    raw_prose: `Turn ${depth} prose`,
    cognition: {
      recall: "",
      feeling: "Calm",
      valence: 0.1,
      arousal: 0.3,
      want: "Hold steady",
      plan: "Observe",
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
    character_state: {
      turn_id: id,
      character_id: "char_primary",
      current_location_id: activeLocationId,
      mood_label: "Calm",
      valence: 0.1,
      arousal: 0.3,
      active_want: "Hold steady",
      active_plan: "Observe",
      relationship_notes: {},
      inventory: [],
    },
    world_snapshot: {
      turn_id: id,
      active_location_id: activeLocationId,
      world_timestamp: "2094-11-14 20:00",
      campaign_elapsed_minutes: depth * 5,
      scene_flags: [],
      visited_location_ids: [activeLocationId],
      visited_container_ids: [],
    },
    created_at: "2026-12-03T12:00:00Z",
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: overrides.id ?? "char_1",
    world_id: overrides.world_id ?? "world_1",
    version: 1,
    name: overrides.name ?? "Kira Vance",
    tagline: "Dockside fixer",
    physical_appearance: "",
    core_persona: "Sharp",
    initial_message: "",
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0,
      arousal: 0.4,
      core_drive: "Leverage",
      core_fear: "Exposure",
      default_want: "Intel",
      default_plan: "Watch",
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
    active_want: "Wait",
    active_plan: "Listen",
    relationship_notes: {},
    inventory: [],
    ...overrides,
  };
}

describe("midCampaignCharacter helpers", () => {
  it("computes unbroken continuous stay boundaries across A -> B -> A transitions", () => {
    const turns = [
      makeTurn("t0", 0, "loc_bar"),
      makeTurn("t1", 1, "loc_bar"),
      makeTurn("t2", 2, "loc_alley"),
      makeTurn("t3", 3, "loc_bar"),
      makeTurn("t4", 4, "loc_bar"),
    ];
    expect(computeContinuousStayInfo(turns, "loc_bar")).toEqual({
      startTurnId: "t3",
      startDepth: 3,
      turnCount: 2,
    });
    expect(computeContinuousStayInfo(turns, "loc_alley")).toBeNull();
    expect(computeContinuousStayInfo([], "loc_bar")).toBeNull();

    // Excludes synthetic __arrival__ turns and returns null if only __arrival__ occurred in suffix
    const arrivalOnly = [
      makeTurn("t0", 0, "loc_alley"),
      makeTurn("t1", 1, "loc_bar", "__arrival__"),
    ];
    expect(computeContinuousStayInfo(arrivalOnly, "loc_bar")).toBeNull();

    const arrivalThenPlayable = [
      makeTurn("t0", 0, "loc_alley"),
      makeTurn("t1", 1, "loc_bar", "__arrival__"),
      makeTurn("t2", 2, "loc_bar", "char_primary"),
      makeTurn("t3", 3, "loc_bar", "char_primary"),
    ];
    expect(computeContinuousStayInfo(arrivalThenPlayable, "loc_bar")).toEqual({
      startTurnId: "t2",
      startDepth: 2,
      turnCount: 2,
    });
  });

  it("filters eligible characters by excluding pending_deletion and active branch states", () => {
    const library = [
      makeCharacter({ id: "char_primary", name: "Primary" }),
      makeCharacter({ id: "char_sibling_only", name: "Sibling Branch Ally" }),
      makeCharacter({ id: "char_archived", name: "Archived", pending_deletion: true }),
      makeCharacter({ id: "char_fresh", name: "Fresh Recruit" }),
    ];
    const activeStates = {
      char_primary: makeCharState("char_primary", "loc_bar"),
    };
    const eligible = getEligibleAddCharacters(library, activeStates);
    expect(eligible.map((c) => c.id)).toEqual(["char_sibling_only", "char_fresh"]);
  });

  it("gates leaf undo-remove strictly to non-primary characters joined on the active leaf turn", () => {
    const campaign: Pick<CampaignRecord, "character_id"> = { character_id: "char_primary" };
    const leafTurn = { id: "turn_4", actor_id: "char_primary" };

    const addedThisTurn = makeCharState("char_new", "loc_bar", {
      join_meta: {
        joined_at_turn_id: "turn_4",
        joined_at_depth: 4,
        join_location_id: "loc_bar",
        entry_mode: "arrived",
      },
    });
    expect(canUndoLeafAddedCharacter("char_new", addedThisTurn, campaign, leafTurn)).toBe(
      true
    );

    // Primary character cannot be undo-removed even if join_meta were synthesized
    expect(
      canUndoLeafAddedCharacter("char_primary", addedThisTurn, campaign, leafTurn)
    ).toBe(false);

    // Disallowed once a later turn advances
    expect(
      canUndoLeafAddedCharacter("char_new", addedThisTurn, campaign, {
        id: "turn_5",
        actor_id: "char_primary",
      })
    ).toBe(false);

    // Disallowed if this character was the turn actor
    expect(
      canUndoLeafAddedCharacter("char_new", addedThisTurn, campaign, {
        id: "turn_4",
        actor_id: "char_new",
      })
    ).toBe(false);
  });

  it("scopes buildCampaignCharacterEntries to active branch character_states instead of stale participant_character_ids", () => {
    const primary = makeCharacter({ id: "char_primary", name: "Primary" });
    const branchAlly = makeCharacter({ id: "char_branch_b", name: "Branch B Ally" });
    const locBar: LocationNode = {
      id: "loc_bar",
      world_id: "world_1",
      name: "Bar",
      summary: "Dive",
      description: "Neon bar",
      environmental_tags: [],
      is_starting_location: true,
      lore_nodes: [],
    };
    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Test",
        world_id: "world_1",
        character_id: "char_primary",
        participant_character_ids: ["char_primary", "char_branch_b"],
        active_leaf_turn_id: "turn_3",
        created_at: "2026-12-03T12:00:00Z",
      },
      active_location: locBar,
      neighbor_locations: [],
      visible_locations: [locBar],
      episodic_chunks: [],
      visible_edges: [],
      present_character_ids: ["char_primary"],
      character_states: {
        char_primary: makeCharState("char_primary", "loc_bar"),
      },
      current_character_state: makeCharState("char_primary", "loc_bar"),
      current_world_snapshot: {
        turn_id: "turn_3",
        active_location_id: "loc_bar",
        world_timestamp: "2094-11-14 20:00",
        campaign_elapsed_minutes: 15,
        scene_flags: [],
      },
      active_branch_turns: [makeTurn("turn_3", 3, "loc_bar")],
      all_turn_nodes: [makeTurn("turn_3", 3, "loc_bar")],
    };

    const entries = buildCampaignCharacterEntries(bundle, primary, [primary, branchAlly]);
    expect(entries.map((e) => e.record.id)).toEqual(["char_primary"]);
  });
});
