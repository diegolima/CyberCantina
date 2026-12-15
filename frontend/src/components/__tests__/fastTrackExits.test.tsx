import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  NeighborLocationView,
  TurnNodeRecord,
} from "../../types";
import { ChatTurnFeed } from "../chat/stage/ChatTurnFeed";
import { FastTravelBannerCard } from "../chat/FastTravelBannerCard";
import { TurnCard } from "../chat/TurnCard";
import { ComposerFooterControls } from "../chat/composer/ComposerFooterControls";
import { BranchGraphDetailBar } from "../story/branchGraph/BranchGraphOverlays";
import { buildBranchGraphModel } from "../story/branchGraphLayout";
import { buildStoryBookmarkItems } from "../story/storyBookmarks";
import { extractBondHistorySeries } from "../world/codexCharacter/relationalHistory";
import { computeContinuousStayInfo } from "../../utils/midCampaignCharacter";
import {
  buildInitialLiveStreamState,
  buildTurnSubmitPayload,
} from "../../utils/turnSubmitPayload";
import {
  FAST_MOVE_EXITS_STORAGE_KEY,
  coalesceFeedSegments,
  groupTurnsWithFastTravelRuns,
  hasFastMoveClientBypass,
  isExitFastTravelCueEligible,
  isFastTravelTurn,
  isSyntheticWaypointTurn,
  loadFastMoveExitsPreference,
  resolveWaypointNodeDescription,
  saveFastMoveExitsPreference,
} from "../../utils/fastTravelHelpers";

const ORIGINAL_WINDOW = (globalThis as { window?: unknown }).window;

afterEach(() => {
  if (ORIGINAL_WINDOW === undefined) {
    delete (globalThis as { window?: unknown }).window;
  } else {
    (globalThis as { window?: unknown }).window = ORIGINAL_WINDOW;
  }
});

function installMockStorage(initial: Record<string, string> = {}) {
  const store = { ...initial };
  (globalThis as { window?: unknown }).window = {
    localStorage: {
      getItem: (k: string) => (k in store ? store[k] : null),
      setItem: (k: string, v: string) => {
        store[k] = v;
      },
    },
  };
  return store;
}

function makeLocations(): { lobby: LocationNode; hallway: LocationNode; study: LocationNode } {
  return {
    lobby: {
      id: "loc_lobby",
      world_id: "w1",
      name: "Main Lobby",
      summary: "Quiet lobby.",
      description: "Stone floor lobby.",
      environmental_tags: [],
      is_starting_location: true,
      is_visited: true,
    },
    hallway: {
      id: "loc_hallway",
      world_id: "w1",
      name: "East Hallway",
      summary: "Carpeted hall.",
      description: "Warm wall sconces.",
      environmental_tags: [],
      is_starting_location: false,
      is_visited: true,
    },
    study: {
      id: "loc_study",
      world_id: "w1",
      name: "Private Study",
      summary: "Mahogany study.",
      description: "Leather chairs.",
      environmental_tags: [],
      is_starting_location: false,
      is_visited: true,
    },
  };
}

function makeCharacter(id: string, name: string, scope: "library" | "world_bundled" = "library"): CharacterRecord {
  return {
    id,
    name,
    tagline: `${name} tagline`,
    physical_appearance: "Measured.",
    core_persona: `${name} persona.`,
    initial_message: "Hello.",
    character_bio: "Bio.",
    voice_anchors: [],
    personality_traits: [],
    moral_code: [],
    quirks_flaws: [],
    communication_style: [],
    equipped: [],
    inventory: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0,
      arousal: 0.3,
      core_drive: "Observe",
      core_fear: "Failure",
      default_want: "Wait",
      default_plan: "Hold",
    },
    memory_shards: [],
    character_scope: scope,
    version: 1,
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeFtTurn(opts: {
  id: string;
  parentId: string | null;
  depth: number;
  fromId: string;
  fromName: string;
  toId: string;
  toName: string;
  edgeId: string;
  mins: number;
  newTs: string;
  accessStatus?: "open" | "accessible_item" | "accessible_clearance";
  viaItem?: string | null;
  companions?: string[];
  missedNotes?: string[];
}): TurnNodeRecord {
  return {
    id: opts.id,
    campaign_id: "camp_1",
    parent_turn_id: opts.parentId,
    depth_index: opts.depth,
    user_message: `I head into ${opts.toName}.`,
    actor_id: "__fast_travel__",
    raw_prose: "",
    cognition: { recall: "", feeling: "Neutral", valence: 0, arousal: 0, want: "Move", plan: "Move", skipped: true },
    cognitions: {},
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: `Move to ${opts.toName}`,
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "move_known",
      active_speaker_id: "__fast_travel__",
      speaker_order: [],
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    post_turn: {
      elapsed_minutes: opts.mins,
      new_world_timestamp: opts.newTs,
      transition_type: "move_existing",
      target_location_id: opts.toId,
      scene_flags_updated: [],
      fast_travel: {
        from_location_id: opts.fromId,
        from_location_name: opts.fromName,
        to_location_id: opts.toId,
        to_location_name: opts.toName,
        edge_id: opts.edgeId,
        direction_label: `To ${opts.toName}`,
        compass_direction: "E",
        elapsed_minutes: opts.mins,
        prev_world_timestamp: "2026-06-15 14:00",
        new_world_timestamp: opts.newTs,
        access_status: opts.accessStatus ?? "open",
        via_item_name: opts.viaItem ?? null,
        companion_ids: opts.companions ? ["c_iris"] : [],
        companion_names: opts.companions ?? [],
        missed_appointment_notes: opts.missedNotes ?? [],
      },
    },
    world_snapshot: {
      turn_id: opts.id,
      world_timestamp: opts.newTs,
      active_location_id: opts.toId,
      scene_flags: [`At ${opts.toName}`],
      visited_location_ids: ["loc_lobby", "loc_hallway", "loc_study"],
      visited_container_ids: [],
    },
    character_states: {},
    recalled_items: [],
    created_at: "2026-06-15T14:00:00Z",
  };
}

function makeRegularTurn(id: string, parentId: string | null, depth: number, locId: string): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: parentId,
    depth_index: depth,
    user_message: depth === 0 ? "" : "I survey the room.",
    actor_id: depth === 0 ? "__narrator__" : "__solo__",
    raw_prose: "Calm silence settles over the hall.",
    cognition: { recall: "", feeling: "Calm", valence: 0, arousal: 0, want: "Observe", plan: "Survey", skipped: true },
    cognitions: {},
    pre_turn: {
      user_sentiment: "calm",
      subtext_interpretation: "Observe",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      active_speaker_id: "__solo__",
      speaker_order: [],
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    world_snapshot: {
      turn_id: id,
      world_timestamp: "2026-06-15 14:00",
      active_location_id: locId,
      scene_flags: [],
      visited_location_ids: ["loc_lobby", "loc_hallway", "loc_study"],
      visited_container_ids: [],
    },
    character_states: {},
    recalled_items: [],
    created_at: "2026-06-15T14:00:00Z",
  };
}

function makeBundleFixture(): {
  bundle: CampaignStateBundle;
  nbHallway: NeighborLocationView;
  nbStudy: NeighborLocationView;
  iris: CharacterRecord;
  bystander: CharacterRecord;
  turns: TurnNodeRecord[];
} {
  const { lobby, hallway, study } = makeLocations();
  const iris = makeCharacter("c_iris", "Iris Vale");
  const bystander = makeCharacter("c_julian", "Julian Cross");
  const t0 = makeRegularTurn("t0", null, 0, lobby.id);
  const t1 = makeFtTurn({
    id: "t1",
    parentId: "t0",
    depth: 1,
    fromId: lobby.id,
    fromName: lobby.name,
    toId: hallway.id,
    toName: hallway.name,
    edgeId: "edge_lh",
    mins: 1,
    newTs: "2026-06-15 14:01",
    companions: ["Iris Vale"],
  });
  const t2 = makeFtTurn({
    id: "t2",
    parentId: "t1",
    depth: 2,
    fromId: hallway.id,
    fromName: hallway.name,
    toId: study.id,
    toName: study.name,
    edgeId: "edge_hs",
    mins: 3,
    newTs: "2026-06-15 14:04",
    accessStatus: "accessible_item",
    viaItem: "Master Keycard",
    companions: ["Iris Vale"],
    missedNotes: ["Julian Cross waited at a private venue."],
  });
  const nbHallway: NeighborLocationView = {
    edge_id: "edge_lh",
    direction_label: "East Corridor",
    compass_direction: "E",
    distance_meters: 70,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
    destination: hallway,
  };
  const nbStudy: NeighborLocationView = {
    edge_id: "edge_hs",
    direction_label: "Study Door",
    compass_direction: "N",
    distance_meters: 210,
    speed_modifier: 1,
    obstacles: ["Jammed debris"],
    is_blocked: false,
    is_secret: false,
    destination: study,
  };
  const baseStates = {
    [iris.id]: {
      turn_id: t2.id,
      character_id: iris.id,
      current_location_id: study.id,
      mood_label: "Calm",
      valence: 0.2,
      arousal: 0.3,
      active_want: "Investigate",
      active_plan: "Follow",
      relationship_notes: {},
      equipped: [],
      inventory: [],
    },
    [bystander.id]: {
      turn_id: t2.id,
      character_id: bystander.id,
      current_location_id: hallway.id,
      mood_label: "Wary",
      valence: 0,
      arousal: 0.4,
      active_want: "Patrol",
      active_plan: "Hold",
      relationship_notes: {},
      equipped: [],
      inventory: [],
    },
  };
  const toSummary = (t: TurnNodeRecord) => ({
    id: t.id,
    campaign_id: t.campaign_id,
    parent_turn_id: t.parent_turn_id,
    depth_index: t.depth_index,
    actor_id: t.actor_id,
    user_message_preview: t.user_message,
    raw_prose_preview: t.raw_prose,
    swipe_group_key: t.parent_turn_id ?? "root",
    active_location_id: t.world_snapshot.active_location_id,
    world_timestamp: t.world_snapshot.world_timestamp,
    notable_event_summary: null,
    is_bookmarked: Boolean(t.is_bookmarked),
    has_user_note: Boolean(t.user_note),
    created_at: t.created_at,
    has_major_event: false,
    is_on_active_branch: true,
  });
  const bundle: CampaignStateBundle = {
    campaign: {
      id: "camp_1",
      name: "Hotel",
      world_id: "w1",
      character_id: iris.id,
      active_leaf_turn_id: t2.id,
      persona_snapshot: {
        id: "p1",
        owner_id: "u1",
        name: "Vex Mercer",
        tagline: "",
        age_is_secret: false,
        physical_appearance: "",
        pronouns: "",
        equipped: [],
        inventory: [],
        lore_entries: [],
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: false,
      },
      created_at: "2026-06-15T14:00:00Z",
    },
    character_records: { [iris.id]: iris, [bystander.id]: bystander },
    present_character_ids: [iris.id],
    active_location: study,
    neighbor_locations: [nbHallway, nbStudy],
    visible_locations: [lobby, hallway, study],
    current_character_state: baseStates[iris.id],
    current_world_snapshot: {
      turn_id: t2.id,
      world_timestamp: "2026-06-15 14:04",
      campaign_elapsed_minutes: 4,
      active_location_id: study.id,
      scene_flags: ["At Private Study"],
      visited_location_ids: [lobby.id, hallway.id, study.id],
      visited_container_ids: [],
      parties: [
        {
          id: "party_user",
          name: "Player Party",
          member_ids: ["user", iris.id],
          leader_id: "user",
          location_id: study.id,
        },
      ],
    },
    character_states: baseStates,
    current_persona_turn_state: {
      turn_id: t2.id,
      equipped: [],
      inventory: [],
      physical_stance: "standing",
      physical_context: "",
      player_bypass_blocked_links: [],
    },
    all_turn_nodes: [t0, t1, t2],
    turn_tree: [t0, t1, t2].map(toSummary),
    active_branch_turns: [t0, t1, t2],
    world_lore_nodes: [],
    episodic_chunks: [],
    all_episodic_chunks: [],
    chapters: [],
    bundle_mode: "full",
  };
  return { bundle, nbHallway, nbStudy, iris, bystander, turns: [t0, t1, t2] };
}

describe("Fast-Track Exits UI & Helpers", () => {
  it("persists Fast Move preference and evaluates spoiler-safe exit cues", () => {
    const store = installMockStorage();
    expect(loadFastMoveExitsPreference()).toBe(true);
    saveFastMoveExitsPreference(false);
    expect(store[FAST_MOVE_EXITS_STORAGE_KEY]).toBe("false");
    expect(loadFastMoveExitsPreference()).toBe(false);
    saveFastMoveExitsPreference(true);
    expect(loadFastMoveExitsPreference()).toBe(true);

    const { bundle, nbHallway, nbStudy, iris, bystander } = makeBundleFixture();
    // nbHallway destination IS occupied by Julian Cross in character_states, yet cue stays TRUE (spoiler-safe!)
    const eligibleOccupiedDest = isExitFastTravelCueEligible({
      nb: nbHallway,
      bundle,
      coLocatedPartyNpcIds: ["c_iris"],
      fastMoveEnabled: true,
      hasClientBypass: false,
    });
    const baseStates = bundle.character_states ?? {};
    const bundleEmptyDest: CampaignStateBundle = {
      ...bundle,
      character_states: {
        ...baseStates,
        [bystander.id]: { ...baseStates[bystander.id], current_location_id: "loc_lobby" },
      },
    };
    const eligibleEmptyDest = isExitFastTravelCueEligible({
      nb: nbHallway,
      bundle: bundleEmptyDest,
      coLocatedPartyNpcIds: ["c_iris"],
      fastMoveEnabled: true,
      hasClientBypass: false,
    });
    expect(eligibleOccupiedDest).toBe(true);
    expect(eligibleEmptyDest).toBe(true);

    // Open exit with obstacle tags is cue-eligible; unvisited, blocked without access, branch-relocked, client bypass, or toggle off -> false
    expect(
      isExitFastTravelCueEligible({
        nb: nbStudy,
        bundle,
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);
    expect(
      isExitFastTravelCueEligible({
        nb: nbStudy,
        bundle: {
          ...bundle,
          current_world_snapshot: {
            ...bundle.current_world_snapshot,
            edge_block_overrides: {
              [`${bundle.active_location.id}->${nbStudy.destination.id}`]: true,
            },
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, destination: { ...nbHallway.destination, is_visited: false } },
        bundle,
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, is_blocked: true },
        bundle,
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle,
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: false,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle,
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: true,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: { ...bundle, present_character_ids: ["c_iris", bystander.id] },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);

    // Stationary NPC party at origin -> false; ongoing appointment on player party or companion -> false
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: {
          ...bundle,
          current_world_snapshot: {
            ...bundle.current_world_snapshot,
            parties: [
              ...(bundle.current_world_snapshot.parties ?? []),
              {
                id: "party_npc",
                name: "Guards",
                member_ids: [bystander.id, "c_extra"],
                leader_id: bystander.id,
                location_id: bundle.active_location.id,
              },
            ],
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: {
          ...bundle,
          current_world_snapshot: {
            ...bundle.current_world_snapshot,
            parties: [
              {
                id: "party_user",
                name: "Player Party",
                member_ids: ["user", iris.id],
                leader_id: "user",
                location_id: bundle.active_location.id,
                movement_plan: {
                  mode: "manual",
                  target_location_ids: [],
                  route_stops: [],
                  loop: false,
                  dwell_minutes: 0,
                  unit_speed_modifier: 1,
                  known_secret_links: [],
                  bypass_blocked_links: [],
                  status: "dwelling",
                  target_index: 0,
                  waypoints: [],
                  leg_elapsed_minutes: 0,
                  dwell_remaining_minutes: 0,
                  in_transit: false,
                  appointments: [
                    {
                      id: "appt_p",
                      location_id: bundle.active_location.id,
                      scheduled_arrival_at: "2026-06-15 14:00",
                      status: "ongoing",
                    },
                  ],
                },
              },
            ],
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: {
          ...bundle,
          character_states: {
            ...baseStates,
            [iris.id]: {
              ...baseStates[iris.id],
              movement_plan: {
                mode: "manual",
                target_location_ids: [],
                route_stops: [],
                loop: false,
                dwell_minutes: 0,
                unit_speed_modifier: 1,
                known_secret_links: [],
                bypass_blocked_links: [],
                status: "dwelling",
                target_index: 0,
                waypoints: [],
                leg_elapsed_minutes: 0,
                dwell_remaining_minutes: 0,
                in_transit: false,
                appointments: [
                  {
                    id: "appt_comp",
                    location_id: bundle.active_location.id,
                    scheduled_arrival_at: "2026-06-15 14:00",
                    status: "ongoing_partial",
                  },
                ],
              },
            },
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);

    // Dormant world_bundled at origin with library companion -> true; sticky world_bundled -> false
    const bundledLocal = makeCharacter("c_local", "Dormant Clerk", "world_bundled");
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: {
          ...bundle,
          present_character_ids: [iris.id, bundledLocal.id],
          character_records: { ...bundle.character_records, [bundledLocal.id]: bundledLocal },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);
    expect(
      isExitFastTravelCueEligible({
        nb: nbHallway,
        bundle: {
          ...bundle,
          present_character_ids: [iris.id, bundledLocal.id],
          character_records: { ...bundle.character_records, [bundledLocal.id]: bundledLocal },
          active_branch_turns: [
            ...bundle.active_branch_turns,
            { ...makeFtTurn({ id: "t_sticky", parentId: "t2", depth: 3, fromId: "loc_lobby", fromName: "Lobby", toId: "loc_study", toName: "Private Study", edgeId: "edge_hs", mins: 1, newTs: "2026-06-15 14:05" }), actor_id: bundledLocal.id },
          ],
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(false);

    // Blocked exit unlocks via standing clearance, player item, branch override, and companion escort item
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, is_blocked: true },
        bundle: {
          ...bundle,
          current_persona_turn_state: {
            turn_id: "t2",
            equipped: [],
            inventory: [
              {
                id: "item_master_pass",
                name: "Master Pass",
                note: "",
                is_secret: false,
                trigger_keywords: [],
                flags: [],
                unlocks_links: [
                  {
                    from_location_id: bundle.active_location.id,
                    to_location_id: nbHallway.destination.id,
                    bidirectional: false,
                  },
                ],
              },
            ],
            physical_stance: "standing",
            physical_context: "",
            player_bypass_blocked_links: [],
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, is_blocked: true },
        bundle: {
          ...bundle,
          current_world_snapshot: {
            ...bundle.current_world_snapshot,
            edge_block_overrides: { [`${bundle.active_location.id}->${nbHallway.destination.id}`]: false },
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, is_blocked: true },
        bundle: {
          ...bundle,
          character_states: {
            ...baseStates,
            [iris.id]: {
              ...baseStates[iris.id],
              inventory: [
                {
                  id: "item_escort_card",
                  name: "Escort Card",
                  note: "",
                  flags: [],
                  unlocks_links: [
                    {
                      from_location_id: bundle.active_location.id,
                      to_location_id: nbHallway.destination.id,
                      bidirectional: false,
                    },
                  ],
                },
              ],
            },
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);

    // Client bypass predicate checks all 6 triggers
    expect(
      hasFastMoveClientBypass({
        cleanDraftText: "",
        mergedProseGuidance: null,
        diceMode: "auto",
        stagedChoicesCount: 0,
        whispersCount: 0,
        hasActiveSlash: false,
      })
    ).toBe(false);
    expect(hasFastMoveClientBypass({ cleanDraftText: "Hello", mergedProseGuidance: null, diceMode: "auto", stagedChoicesCount: 0, whispersCount: 0, hasActiveSlash: false })).toBe(true);
    expect(hasFastMoveClientBypass({ cleanDraftText: "", mergedProseGuidance: "Tense", diceMode: "auto", stagedChoicesCount: 0, whispersCount: 0, hasActiveSlash: false })).toBe(true);
    expect(hasFastMoveClientBypass({ cleanDraftText: "", mergedProseGuidance: null, diceMode: "forced", stagedChoicesCount: 0, whispersCount: 0, hasActiveSlash: false })).toBe(true);
    expect(hasFastMoveClientBypass({ cleanDraftText: "", mergedProseGuidance: null, diceMode: "auto", stagedChoicesCount: 1, whispersCount: 0, hasActiveSlash: false })).toBe(true);
    expect(hasFastMoveClientBypass({ cleanDraftText: "", mergedProseGuidance: null, diceMode: "auto", stagedChoicesCount: 0, whispersCount: 1, hasActiveSlash: false })).toBe(true);
    expect(hasFastMoveClientBypass({ cleanDraftText: "", mergedProseGuidance: null, diceMode: "auto", stagedChoicesCount: 0, whispersCount: 0, hasActiveSlash: true })).toBe(true);

    // Blocked exit with standing clearance unlocks cue
    expect(
      isExitFastTravelCueEligible({
        nb: { ...nbHallway, is_blocked: true },
        bundle: {
          ...bundle,
          current_persona_turn_state: {
            turn_id: "t2",
            equipped: [],
            inventory: [],
            physical_stance: "standing",
            physical_context: "",
            player_bypass_blocked_links: [
              {
                from_location_id: bundle.active_location.id,
                to_location_id: nbHallway.destination.id,
                bidirectional: false,
              },
            ],
          },
        },
        coLocatedPartyNpcIds: ["c_iris"],
        fastMoveEnabled: true,
        hasClientBypass: false,
      })
    ).toBe(true);
  });

  it("renders Fast Move toggle and effective spatial access badges inside ComposerFooterControls Exits menu", () => {
    const { bundle, nbHallway, nbStudy, iris } = makeBundleFixture();
    const locKeyRoom = { ...nbHallway.destination, id: "loc_key", name: "Key Vault" };
    const locRelocked = { ...nbStudy.destination, id: "loc_relock", name: "Relocked Wing" };
    const locBranchOpen = { ...nbStudy.destination, id: "loc_bopen", name: "Unbolted Door" };
    const nbBlocked: NeighborLocationView = {
      ...nbStudy,
      edge_id: "edge_blk",
      is_blocked: true,
      obstacles: ["Steel Gate"],
    };
    const nbKeyAccessible: NeighborLocationView = {
      ...nbHallway,
      edge_id: "edge_key",
      is_blocked: true,
      destination: locKeyRoom,
    };
    const nbBranchUnlocked: NeighborLocationView = {
      ...nbStudy,
      edge_id: "edge_bopen",
      is_blocked: true,
      destination: locBranchOpen,
    };
    const nbBranchRelocked: NeighborLocationView = {
      ...nbHallway,
      edge_id: "edge_relock",
      is_blocked: false,
      destination: locRelocked,
    };
    const accessBundle = {
      ...bundle,
      current_world_snapshot: {
        ...bundle.current_world_snapshot,
        edge_block_overrides: {
          [`${bundle.active_location.id}->${locBranchOpen.id}`]: false,
          [`${bundle.active_location.id}->${locRelocked.id}`]: true,
        },
      },
      current_persona_turn_state: {
        turn_id: "t2",
        equipped: [],
        inventory: [
          {
            id: "item_vault_key",
            name: "Vault Key",
            unlocks_links: [
              {
                from_location_id: bundle.active_location.id,
                to_location_id: locKeyRoom.id,
                bidirectional: true,
              },
            ],
          },
        ],
        physical_stance: "standing",
        physical_context: "",
        player_bypass_blocked_links: [],
      },
    } as unknown as CampaignStateBundle;

    const html = renderToStaticMarkup(
      <ComposerFooterControls
        isGmActive={false}
        narratorBtnRef={{ current: null }}
        exitsBtnRef={{ current: null }}
        activePopover="exits"
        setActivePopover={() => {}}
        activeTray="none"
        setActiveTray={() => {}}
        handleInvokeNarrator={() => {}}
        searchCooldownRemaining={0}
        isGmMode={false}
        isBusy={false}
        editingTurn={null}
        neighborLocations={[
          nbHallway,
          nbBlocked,
          nbKeyAccessible,
          nbBranchUnlocked,
          nbBranchRelocked,
        ]}
        handleQuickExit={() => {}}
        fastMove={{
          enabled: true,
          onToggle: () => {},
          eligibleEdgeIds: new Set(["edge_lh", "edge_key", "edge_bopen"]),
          travelBundle: accessBundle,
        }}
        presentCharacters={[iris]}
        totalStagedOptionsCount={0}
        showRouteControls={false}
        routeMenuOpen={false}
        setRouteMenuOpen={() => {}}
        campaignRoutingMode="auto"
        enabledRoutingRules={[]}
        diceMode="auto"
        setDiceMode={() => {}}
        diceOverride=""
        setDiceOverride={() => {}}
        hasActiveGates={false}
        handleCancelEdit={() => {}}
        isStreaming={false}
        isPhase4Running={false}
        slashHardError={null}
        partySlashWarning={null}
        inputText=""
        activeSlash={null}
      />
    );
    expect(html).toContain('role="switch"');
    expect(html).toContain('aria-checked="true"');
    expect(html).toContain("Fast Move");
    expect(html).toContain("exits-fast-move-badge");
    expect(html).toContain("exits-item-badges");
    expect(html).toContain("East Hallway");
    expect(html).toContain("badge-locked");
    expect(html).toContain("Blocked (Steel Gate)");
    expect(html).toContain("badge-accessible");
    expect(html).toContain("Accessible via Vault Key");
    expect(html).toContain("badge-branch-unlocked");
    expect(html).toContain("Branch-Unlocked");
  });

  it("builds fast_travel_edge_id payload and initial pending liveStream state", () => {
    const { bundle } = makeBundleFixture();
    const payloadWithEdge = buildTurnSubmitPayload(
      { userMessage: "Go east", fastTravelEdgeId: "edge_lh" },
      "t0",
      null,
      null
    );
    expect(payloadWithEdge.fast_travel_edge_id).toBe("edge_lh");

    const payloadWithoutEdge = buildTurnSubmitPayload(
      { userMessage: "Go east", fastTravelEdgeId: null },
      "t0",
      null,
      null
    );
    expect(payloadWithoutEdge.fast_travel_edge_id).toBeUndefined();

    const streamPending = buildInitialLiveStreamState({
      opts: { userMessage: "Go east", fastTravelEdgeId: "edge_lh" },
      bundle,
      cleanUserMessage: "Go east",
      effectiveProseGuidance: null,
    });
    expect(streamPending.isFastTravelPending).toBe(true);
    expect(streamPending.phaseStatus).toBe("Moving via exit...");

    const streamNormal = buildInitialLiveStreamState({
      opts: { userMessage: "Look" },
      bundle,
      cleanUserMessage: "Look",
      effectiveProseGuidance: null,
    });
    expect(streamNormal.isFastTravelPending).toBe(false);
  });

  it("coalesces consecutive fast-travel banners, handles Undo/highlight/LoadEarlier, and suppresses empty pending liveStream", () => {
    const { bundle, turns, iris } = makeBundleFixture();
    const [t0, t1, t2] = turns;

    const grouped = groupTurnsWithFastTravelRuns([
      { turn: t0, turnIdx: 0 },
      { turn: t1, turnIdx: 1 },
      { turn: t2, turnIdx: 2 },
    ]);
    expect(grouped).toHaveLength(2);
    expect(grouped[0].kind).toBe("single");
    expect(grouped[1]).toEqual({ kind: "fast_travel_group", turns: [t1, t2], startTurnIdx: 1 });

    const coalesced = coalesceFeedSegments([
      { kind: "turn", turn: t0, turnIdx: 0 },
      { kind: "turn", turn: t1, turnIdx: 1 },
      { kind: "turn", turn: t2, turnIdx: 2 },
    ]);
    expect(coalesced.map((c) => c.kind)).toEqual(["turn", "fast_travel_group"]);

    const bannerHtml = renderToStaticMarkup(
      <FastTravelBannerCard
        turns={[t1, t2]}
        lastTurnId={t2.id}
        highlightedTurnId={t1.id}
        hasDeleteLastHandler={true}
        onDeleteLast={() => {}}
      />
    );
    expect(bannerHtml).toContain("Moved: Main Lobby → East Hallway → Private Study");
    expect(bannerHtml).toContain("4 min (2 hops)");
    expect(bannerHtml).toContain("via Master Keycard");
    expect(bannerHtml).toContain("with Iris Vale");
    expect(bannerHtml).toContain("Julian Cross waited at a private venue.");
    expect(bannerHtml).toContain(`data-turn-id="${t1.id}"`);
    expect(bannerHtml).toContain(`data-turn-id="${t2.id}"`);
    expect(bannerHtml).toContain("Undo");

    const lockedBannerHtml = renderToStaticMarkup(
      <FastTravelBannerCard
        turns={[t2]}
        lastTurnId={t2.id}
        hasDeleteLastHandler={true}
        lastHopChapterLocked={true}
        onDeleteLast={() => {}}
      />
    );
    expect(lockedBannerHtml).toContain('title="Protected inside a closed chapter"');

    // Feed renders Load Earlier before first unchaptered item and hides empty pending LiveStreamingTurnCard
    const feedHtml = renderToStaticMarkup(
      <ChatTurnFeed
        turnFeedRef={{ current: null }}
        gmDrawerRef={{ current: null }}
        bundle={{
          ...bundle,
          bundle_mode: "slim",
          turn_window: {
            unchaptered_total_count: 8,
            loaded_unchaptered_count: 3,
            hidden_unchaptered_count: 5,
            oldest_loaded_turn_id: t0.id,
            has_more_earlier: true,
          },
        }}
        character={iris}
        allCampaignCharacters={[iris]}
        presentCharacterIds={[iris.id]}
        siblingsByParent={{}}
        childCountByParent={{}}
        activeLeafContinuationCount={0}
        lastBranchTurn={t2}
        lastTurnId={t2.id}
        isBusy={true}
        isDeletingTurn={false}
        isMobileLayout={false}
        editingTurn={null}
        hasDeleteLastHandler={true}
        highlightedTurnId={null}
        openCognitionIds={{}}
        openMemoryIds={{}}
        arrivalManualOverrides={{}}
        expandedChapterIds={{}}
        setExpandedChapterIds={() => {}}
        lazyTurns={{
          expandedChapterIds: {},
          loadedChaptersById: {},
          chapterLoadingIds: {},
          chapterErrorsById: {},
          isLoadingEarlier: false,
          loadEarlierError: null,
          toggleChapter: () => {},
          retryChapter: () => {},
          loadEarlierUnchapteredTurns: async () => null,
          ensureTurnLoaded: async () => true,
          patchLoadedTurn: () => {},
          resetAll: () => {},
        }}
        phase3Progress={null}
        phase4ProgressByTurn={{}}
        liveStream={{
          userMessage: "I head to Study",
          proseGuidance: null,
          preTurn: null,
          recalledItems: [],
          cognitionRaw: "",
          cognitionParsed: null,
          proseText: "",
          phaseStatus: "Moving via exit...",
          isFastTravelPending: true,
        }}
        routingConfig={null}
        openTurnPopover={null}
        setOpenTurnPopover={() => {}}
        showJumpToLatest={false}
        setShowJumpToLatest={() => {}}
        onToggleArrivalCard={() => {}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onBranchFromTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onRetryWithRoute={() => {}}
        onDeleteLast={() => {}}
        setActiveAgentModal={() => {}}
        onOpenContextHealthTurn={() => {}}
        onSendTurn={() => {}}
        gmTalk={{} as never}
        gmUnlockLore={false}
      />
    );
    expect(feedHtml).toContain("Load earlier turns (5 hidden)");
    expect(feedHtml).toContain("Moved: Main Lobby → East Hallway → Private Study");
    expect(feedHtml).not.toContain("Moving via exit...");

    // Standalone TurnCard delegates __fast_travel__ to FastTravelBannerCard
    const cardHtml = renderToStaticMarkup(
      <TurnCard
        turn={t1}
        turnIdx={1}
        bundle={bundle}
        character={iris}
        allCampaignCharacters={[iris]}
        presentCharacterIds={[iris.id]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onDeleteLast={() => {}}
        onOpenAgentModal={() => {}}
      />
    );
    expect(cardHtml).toContain("fast-travel-banner");

    // Standalone TurnCard honors isChapterBoundaryLocked and FastTravelBannerCard honors lastHopHasDescendants
    const cardLockedHtml = renderToStaticMarkup(
      <TurnCard
        turn={t2}
        turnIdx={2}
        lastTurnId={t2.id}
        bundle={bundle}
        character={iris}
        allCampaignCharacters={[iris]}
        presentCharacterIds={[iris.id]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
        isChapterBoundaryLocked={true}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onDeleteLast={() => {}}
        onOpenAgentModal={() => {}}
      />
    );
    expect(cardLockedHtml).toContain('title="Protected inside a closed chapter"');

    const descLockedHtml = renderToStaticMarkup(
      <FastTravelBannerCard
        turns={[t2]}
        lastTurnId={t2.id}
        hasDeleteLastHandler={true}
        lastHopHasDescendants={true}
        onDeleteLast={() => {}}
      />
    );
    expect(descLockedHtml).toContain('title="Cannot undo a fast move that has descendant branches"');

    // Expanded chapter coalesces adjacent __fast_travel__ hops inside ChapterCard
    const chFeedHtml = renderToStaticMarkup(
      <ChatTurnFeed
        turnFeedRef={{ current: null }}
        gmDrawerRef={{ current: null }}
        bundle={{
          ...bundle,
          chapters: [
            {
              id: "ch_1",
              campaign_id: "camp_1",
              chapter_number: 1,
              title: "Corridors",
              summary: "Moving through halls.",
              start_turn_id: t0.id,
              end_turn_id: t2.id,
              start_turn_depth: 0,
              end_turn_depth: 2,
              turn_count: 3,
              is_latest_on_branch: true,
              novel_prose: "",
              status: "ready",
              user_edited: false,
              pov_mode: "third_person",
              length_preset: "standard",
              steering_note: "",
              created_at: "2026-06-15T14:05:00Z",
              updated_at: "2026-06-15T14:05:00Z",
            },
          ],
        }}
        character={iris}
        allCampaignCharacters={[iris]}
        presentCharacterIds={[iris.id]}
        siblingsByParent={{}}
        childCountByParent={{}}
        activeLeafContinuationCount={0}
        lastBranchTurn={t2}
        lastTurnId={t2.id}
        isBusy={false}
        isDeletingTurn={false}
        isMobileLayout={false}
        editingTurn={null}
        hasDeleteLastHandler={true}
        highlightedTurnId={null}
        openCognitionIds={{}}
        openMemoryIds={{}}
        arrivalManualOverrides={{}}
        expandedChapterIds={{ ch_1: true }}
        setExpandedChapterIds={() => {}}
        phase3Progress={null}
        phase4ProgressByTurn={{}}
        liveStream={null}
        routingConfig={null}
        openTurnPopover={null}
        setOpenTurnPopover={() => {}}
        showJumpToLatest={false}
        setShowJumpToLatest={() => {}}
        onToggleArrivalCard={() => {}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onBranchFromTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onRetryWithRoute={() => {}}
        onDeleteLast={() => {}}
        setActiveAgentModal={() => {}}
        onOpenContextHealthTurn={() => {}}
        onSendTurn={() => {}}
        gmTalk={{} as never}
        gmUnlockLore={false}
      />
    );
    expect(chFeedHtml).toContain("Moved: Main Lobby → East Hallway → Private Study");
    expect(chFeedHtml).toContain("4 min (2 hops)");
  });

  it("absorbs __fast_travel__ waypoints identically to __arrival__ across story graph, bookmarks, stays, and relational history", () => {
    const { bundle, turns, iris } = makeBundleFixture();
    const [t0, t1, t2] = turns;
    expect(isFastTravelTurn(t1)).toBe(true);
    expect(isSyntheticWaypointTurn(t1)).toBe(true);
    expect(resolveWaypointNodeDescription(t1, "East Hallway")).toBe("Fast Move: East Hallway");

    const bookmarkedFt: TurnNodeRecord = { ...t1, is_bookmarked: true, user_note: "Ignored" };
    const bookmarkedReal: TurnNodeRecord = {
      ...makeRegularTurn("t_real", "t0", 1, "loc_lobby"),
      is_bookmarked: true,
      user_note: "Start",
    };
    const bmItems = buildStoryBookmarkItems(
      [t0, bookmarkedReal, bookmarkedFt, t2],
      [t0, bookmarkedReal, bookmarkedFt, t2],
      { loc_lobby: "Main Lobby", loc_hallway: "East Hallway" }
    );
    expect(bmItems.map((i) => i.turn.id)).toEqual([bookmarkedReal.id]);

    const stay = computeContinuousStayInfo([t0, t1], "loc_hallway");
    expect(stay).toBeNull();

    const irisState = (bundle.character_states ?? {})[iris.id];
    const series = extractBondHistorySeries({
      characterId: iris.id,
      targetId: "user",
      activeBranchTurns: [
        t0,
        {
          ...t1,
          character_states: {
            [iris.id]: {
              ...irisState,
              care_state: {
                schema_version: 1,
                is_provisional: false,
                state_elapsed_minutes: 1,
                valence: 0.2,
                arousal: 0.3,
                dominance: 0,
                composure: 0.8,
                mood_variance: [0.1, 0.1, 0.1],
                active_emotion: "default",
                short_mood_label: "Calm",
                outward_demeanor: "Composed",
                active_worldview: { benevolence: 0.2, belonging: 0.4, agency: 0.5 },
                appraisal: { threat: 0, coping: 0.8, goal_congruence: 0.5, ambiguity: 0.1 },
                relations: {
                  user: {
                    target_id: "user",
                    warmth: 0.5,
                    respect: 0.5,
                    trust: 0.9,
                    power: 0,
                    grievance: 0,
                    obligation: 0,
                    consolidated_warmth: 0.4,
                    consolidated_trust: 0.8,
                    episodic_note: "Steady",
                  },
                },
              },
            },
          },
        },
      ],
    });
    expect(series.every((pt) => pt.turnId !== t1.id)).toBe(true);

    const model = buildBranchGraphModel({
      allTurns: [t0, t1, t2],
      activeBranchTurns: [t0, t1, t2],
      activeLeafId: t2.id,
      locationNamesById: {
        loc_lobby: "Main Lobby",
        loc_hallway: "East Hallway",
        loc_study: "Private Study",
      },
      episodicChunks: [],
      expandedEpisodeIds: new Set<string>(),
    });
    const ftNode = model.nodes.find((n) => n.kind === "waypoint" && n.turn.id === t1.id);
    expect(ftNode).toBeDefined();

    const overlaysHtml = renderToStaticMarkup(
      <BranchGraphDetailBar
        selectedNode={ftNode ?? null}
        selectedEpisodeGroup={null}
        selectedEpisodeVariantInfo={null}
        isMutatingLocked={false}
        isSwitching={false}
        showAllSwipes={false}
        expandedAnchors={new Set<string>()}
        onStepEpisodeVariant={() => {}}
        onToggleEpisodeExpanded={() => {}}
        onSwitchTimeline={() => {}}
        onZoomToTurn={() => {}}
        onBranchFromTurn={() => {}}
        onToggleExpandedAnchor={() => {}}
      />
    );
    expect(overlaysHtml).toContain("Fast Move to East Hallway");
  });
});
