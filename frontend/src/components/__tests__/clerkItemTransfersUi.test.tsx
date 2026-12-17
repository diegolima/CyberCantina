import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { computeAgentPillSpecs } from "../chat/turnCard/turnCardHelpers";
import { ClerkChangesModalView } from "../inspector/agentChanges/ClerkChangesModalView";
import type {
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  TurnNodeRecord,
  WorldStateSnapshot,
} from "../../types";

const HALL: LocationNode = {
  id: "loc_hall",
  world_id: "w1",
  name: "Great Hall",
  summary: "Oak-paneled hall.",
  description: "Long oak table.",
  environmental_tags: [],
  is_starting_location: true,
};

const SNAP: WorldStateSnapshot = {
  turn_id: "t1",
  world_timestamp: "2026-09-01 09:02",
  campaign_elapsed_minutes: 2,
  active_location_id: HALL.id,
  scene_flags: [],
  visited_location_ids: [HALL.id],
};

const VERONIKA: CharacterRecord = {
  id: "char_veronika",
  version: 1,
  world_id: "w1",
  name: "Veronika",
  tagline: "Dean",
  physical_appearance: "Tailored blazer",
  core_persona: "Composed",
  communication_style: ["Crisp"],
  quirks_flaws: [],
  moral_code: ["Order"],
  baseline_psyche: {
    mood_label: "Composed",
    valence: 0,
    arousal: 0.2,
    core_drive: "Order",
    core_fear: "Scandal",
    default_want: "Oversee college",
    default_plan: "Maintain decorum",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-09-01T09:00:00Z",
};

describe("ClerkChangesModalView item transfers & room drops", () => {
  it("renders item_transfers and deduplicates explicit location drops while keeping unclaimed drops", () => {
    const turn: TurnNodeRecord = {
      id: "t1",
      campaign_id: "c1",
      parent_turn_id: "t0",
      depth_index: 1,
      user_message: "Take the key.",
      actor_id: "char_veronika",
      raw_prose: "Veronika hands you the key and sets down her shawl.",
      cognition: { feeling: "Calm", valence: 0, arousal: 0.2, want: "Help", plan: "Give key", recall: "" },
      pre_turn: {
        user_sentiment: "neutral",
        subtext_interpretation: "",
        mentioned_entities: [],
        memory_search_queries: [],
        spatial_intent: "stay",
        active_speaker_id: "char_veronika",
        speaker_order: ["char_veronika"],
        mechanics_check: {
          requires_roll: false,
          action_description: "",
          skill_or_approach: "",
          difficulty_class: 10,
          relevant_modifier: 0,
        },
      },
      world_snapshot: SNAP,
      post_turn: {
        elapsed_minutes: 0,
        transition_type: "stay",
        scene_flags_updated: [],
        scene_flags_removed: [],
        character_deltas: {},
        arbitration_notes: [],
        item_transfers: [
          {
            item_id: "tpl_inv_apt01",
            item_name: "Keys to Staff Apartment 01",
            from_holder_id: "char_veronika",
            from_holder_name: "Veronika",
            to_holder_id: "player",
            to_holder_name: "Jake",
            spawned_prop_id: null,
          },
          {
            item_id: "p_badge",
            item_name: "Staff ID Badge",
            from_holder_id: "player",
            from_holder_name: "Jake",
            to_holder_id: "location",
            to_holder_name: "Great Hall",
            spawned_prop_id: "prop_dedup_1",
          },
        ],
        dropped_item_props: [
          {
            prop_id: "prop_dedup_1",
            item_id: "p_badge",
            item_name: "Staff ID Badge",
            from_character_id: "player",
            from_character_name: "Jake",
            location_id: HALL.id,
            location_name: "Great Hall",
          },
          {
            prop_id: "prop_npc_drop",
            item_id: "item_shawl",
            item_name: "Woolen Shawl",
            from_character_id: "char_veronika",
            from_character_name: "Veronika",
            location_id: HALL.id,
            location_name: "Great Hall",
          },
        ],
      },
      recalled_items: [],
      created_at: "2026-09-01T09:02:00Z",
    };

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "c1",
        name: "St. Jude",
        world_id: "w1",
        character_id: VERONIKA.id,
        participant_character_ids: [VERONIKA.id],
        world_settings: { describe_on_first_visit: false, unlock_lore: false },
        active_leaf_turn_id: "t1",
        created_at: "2026-09-01T09:00:00Z",
      },
      active_branch_turns: [turn],
      all_turn_nodes: [turn],
      current_world_snapshot: SNAP,
      current_character_state: null,
      character_states: {},
      character_records: { [VERONIKA.id]: VERONIKA },
      present_character_ids: [VERONIKA.id],
      active_location: HALL,
      neighbor_locations: [],
      visible_locations: [HALL],
      visible_edges: [],
      episodic_chunks: [],
    };

    const html = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turn.id, agentKey: "clerk" }}
        bundle={bundle}
        turn={turn}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="clerk-title"
        onClose={() => {}}
      />
    );

    expect(html).toContain("Inventory, Transfers &amp; Room Props");
    expect(html).toContain("Keys to Staff Apartment 01");
    expect(html).toContain("Veronika");
    expect(html).toContain("Jake");
    expect(html).toContain("Great Hall (dropped)");
    expect(html).toContain("Dropped by Veronika in Great Hall");
    expect(html).toContain("Woolen Shawl");
    expect(html).not.toContain("Dropped by Jake in Great Hall");
    expect(html).not.toContain("environment composition and world clock maintained steady state");

    // Verify resolved claimed_props and deduplicated symmetric player item deltas
    const playerDeltaTurn: TurnNodeRecord = {
      ...turn,
      world_snapshot: {
        ...SNAP,
        spawned_props: [
          {
            id: "prop_spawn_lantern",
            name: "Brass Storm Lantern",
            note: "Still warm.",
            flags: [],
            location_id: HALL.id,
            is_hidden: false,
          },
        ],
      },
      post_turn: {
        elapsed_minutes: 0,
        transition_type: "stay",
        scene_flags_updated: [],
        scene_flags_removed: [],
        character_deltas: {},
        arbitration_notes: [],
        item_transfers: [
          {
            item_id: "tpl_inv_apt01",
            item_name: "Keys to Staff Apartment 01",
            from_holder_id: "char_veronika",
            from_holder_name: "Veronika",
            to_holder_id: "player",
            to_holder_name: "Jake",
          },
        ],
        claimed_props: [
          { prop_id: "prop_spawn_lantern", holder_id: "player" },
          { prop_id: "prop_unknown_id", holder_id: VERONIKA.id },
        ],
        player_items_equipped: ["Service Pistol"],
        player_items_unequipped: ["Travel Cloak"],
        player_items_obtained: [
          "Keys to Staff Apartment 01",
          "Brass Storm Lantern",
          "Silver Pocket Watch",
        ],
        player_items_consumed: ["Spiced Tea Tonic"],
        player_items_removed: ["Cracked Vial"],
      },
    };
    const deltaHtml = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turn.id, agentKey: "clerk" }}
        bundle={{
          ...bundle,
          active_location: {
            ...HALL,
            props: [{ id: "prop_room_key", name: "Master Key", note: "", flags: [], is_hidden: false }],
          },
        }}
        turn={playerDeltaTurn}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="clerk-title-delta"
        onClose={() => {}}
      />
    );
    expect(deltaHtml).toContain("Room Prop Claimed by Player (You)");
    expect(deltaHtml).toContain("Brass Storm Lantern");
    expect(deltaHtml).toContain("Room Prop Claimed by Veronika");
    expect(deltaHtml).toContain("prop_unknown_id");
    expect(deltaHtml).toContain("Player Equipped");
    expect(deltaHtml).toContain("Service Pistol");
    expect(deltaHtml).toContain("Player Unequipped");
    expect(deltaHtml).toContain("Travel Cloak");
    expect(deltaHtml).toContain("Player Obtained");
    expect(deltaHtml).toContain("Silver Pocket Watch");
    expect(deltaHtml).toContain("Player Consumed");
    expect(deltaHtml).toContain("Spiced Tea Tonic");
    expect(deltaHtml).toContain("Player Removed");
    expect(deltaHtml).toContain("Cracked Vial");
    expect(deltaHtml).not.toContain("environment composition and world clock maintained steady state");
    expect(deltaHtml).not.toContain(">Keys to Staff Apartment 01,");
    expect(deltaHtml).not.toContain("Brass Storm Lantern, Silver Pocket Watch");

    // Verify zero-elapsed turn pill still counts item_transfers, dropped_item_props, and items_consumed
    const pillTurn: TurnNodeRecord = {
      ...turn,
      post_turn: {
        ...turn.post_turn!,
        character_deltas: {
          [VERONIKA.id]: {
            mood_label: "Calm",
            valence_delta: 0,
            arousal_delta: 0,
            stance_updates: {},
            items_equipped: [],
            items_unequipped: [],
            items_obtained: [],
            items_removed: [],
            items_consumed: ["Spiced Tea Flask"],
            location_transition: "stay_here",
            new_memories: [],
          },
        },
      },
    };
    const pills = computeAgentPillSpecs(pillTurn, bundle, {});
    const clerkPill = pills.find((p) => p.agentKey === "clerk");
    const npcPill = pills.find((p) => p.agentKey === VERONIKA.id);
    expect(clerkPill?.mutations).toBe(4); // 2 item_transfers + 2 dropped_item_props
    expect(npcPill?.mutations).toBe(1); // 1 items_consumed

    // Negative case: unresolved provisional item_transfers must NOT leak raw item IDs
    const provisionalOnlyTurn: TurnNodeRecord = {
      ...turn,
      post_turn: null,
    };
    const provisionalHtml = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turn.id, agentKey: "clerk" }}
        bundle={bundle}
        turn={provisionalOnlyTurn}
        parentTurn={null}
        isReconciled={false}
        progressAgent={{
          agentKey: "clerk",
          kind: "world_clerk",
          label: "clerk",
          channel: "local",
          status: "completed",
          reconciled: false,
          provisionalWorldDelta: {
            elapsed_minutes: 0,
            transition_type: "stay",
            scene_flags_updated: [],
            scene_flags_removed: [],
            item_transfers: [
              {
                item_id: "raw_secret_item_id",
                from_holder_id: VERONIKA.id,
                to_holder_id: "player",
              },
            ],
          },
        }}
        dialogRef={{ current: null }}
        titleId="clerk-title-prov"
        onClose={() => {}}
      />
    );
    expect(provisionalHtml).not.toContain("raw_secret_item_id");
    expect(provisionalHtml).not.toContain("Inventory, Transfers &amp; Room Props");
  });
});
