import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  TurnNodeRecord,
} from "../../types";
import { AgentChangesModal } from "../inspector/AgentChangesModal";
import {
  AgentModalCard,
  resolveAgentTargetDisplayName,
} from "../inspector/agentChanges/agentChangesShared";

function makeBundleAndTurn(): { bundle: CampaignStateBundle; turn1: TurnNodeRecord } {
  const char: CharacterRecord = {
    id: "char_1",
    world_id: "w1",
    version: 1,
    name: "Mira Vance",
    tagline: "Quartermaster",
    physical_appearance: "Canvas coat",
    core_persona: "Pragmatic",
    initial_message: "Inventory checked.",
    communication_style: ["Crisp"],
    baseline_psyche: {
      mood_label: "Steady",
      valence: 0.2,
      arousal: 0.4,
      core_drive: "Order",
      core_fear: "Shortages",
      default_want: "Audit supplies",
      default_plan: "Count crates",
    },
    voice_anchors: [],
    equipped: [],
    inventory: [],
    memory_shards: [],
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    created_at: "2026-12-11T00:00:00Z",
  };
  const state: CharacterStateSnapshot = {
    turn_id: "turn_0",
    character_id: char.id,
    current_location_id: "loc_1",
    mood_label: "Steady",
    valence: 0.2,
    arousal: 0.4,
    active_want: "Audit supplies",
    active_plan: "Count crates",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  const turn0: TurnNodeRecord = {
    id: "turn_0",
    campaign_id: "camp_1",
    parent_turn_id: null,
    depth_index: 0,
    user_message: "",
    actor_id: char.id,
    raw_prose: "Ready.",
    cognition: {
      recall: "",
      feeling: "Steady",
      valence: 0.2,
      arousal: 0.4,
      want: "Audit",
      plan: "Wait",
      skipped: false,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "none",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "General",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      active_speaker_id: char.id,
      speaker_order: [char.id],
    },
    character_state: state,
    character_states: { [char.id]: state },
    world_snapshot: {
      turn_id: "turn_0",
      world_timestamp: "Day 1, 08:00",
      active_location_id: "loc_1",
      scene_flags: [],
      parties: [],
    },
    recalled_items: [],
    created_at: "2026-12-11T08:00:00Z",
  };

  const turn1: TurnNodeRecord = {
    ...turn0,
    id: "turn_1",
    parent_turn_id: "turn_0",
    depth_index: 1,
    post_turn: {
      elapsed_minutes: 15,
      transition_type: "stay",
      target_location_id: "loc_1",
      scene_flags_updated: ["very_long_flag_token_without_spaces_for_wrapping_verification"],
      notable_event_summary: "Unbroken_long_summary_token_to_verify_card_wrapping_and_scroll",
      objective_transitions: {
        [char.id]: {
          action: "set",
          previous_objective: null,
          new_objective: {
            summary: "Secure dockside manifest",
            deadline_cue: "before midnight",
            set_at_turn_depth: 1,
          },
          disruption_triggered: true,
        },
      },
      character_deltas: {
        [char.id]: {
          mood_label: "Focused",
          valence_delta: 0.1,
          arousal_delta: 0.1,
          updated_want: "Secure manifest",
          stance_updates: {},
          items_equipped: [],
          items_unequipped: [],
          items_obtained: [],
          items_removed: [],
          location_transition: "stay_here",
          new_memories: [],
        },
      },
      character_names: { [char.id]: char.name },
    },
  };

  const bundle: CampaignStateBundle = {
    campaign: {
      id: "camp_1",
      name: "Dockside",
      world_id: "w1",
      character_id: char.id,
      active_leaf_turn_id: "turn_1",
      prompt_preset_id: "default",
      created_at: "2026-12-11T00:00:00Z",
    },
    active_location: {
      id: "loc_1",
      world_id: "w1",
      name: "Dock 4",
      summary: "Cargo bay",
      description: "Cargo bay.",
      environmental_tags: [],
      is_starting_location: true,
      props: [],
      lore_nodes: [],
    },
    visible_locations: [
      {
        id: "loc_1",
        world_id: "w1",
        name: "Dock 4",
        summary: "Cargo bay",
        description: "Cargo bay.",
        environmental_tags: [],
        is_starting_location: true,
        props: [],
        lore_nodes: [],
      },
    ],
    present_character_ids: [char.id],
    character_records: { [char.id]: char },
    all_turn_nodes: [turn0, turn1],
    active_branch_turns: [turn0, turn1],
    current_character_state: state,
    character_states: { [char.id]: state },
    neighbor_locations: [],
    current_world_snapshot: turn1.world_snapshot,
    episodic_chunks: [],
  };

  return { bundle, turn1 };
}

describe("AgentChangesModal scroll & collapsible card contract", () => {
  it("renders Clerk and Character modals with collapsible aria-expanded cards, headerMeta badges, and scroll sheet classes", () => {
    const { bundle, turn1 } = makeBundleAndTurn();

    const clerkHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: turn1.id, agentKey: "clerk" }}
        bundle={bundle}
        onClose={() => {}}
      />
    );
    expect(clerkHtml).toContain("modal-panel agent-changes-modal-panel");
    expect(clerkHtml).toContain("modal-body agent-changes-modal-body");
    expect(clerkHtml).not.toContain("max-height:90vh");
    expect(clerkHtml).toContain('aria-expanded="true"');
    expect(clerkHtml).toContain("agent-modal-card-header agent-modal-card-toggle");
    expect(clerkHtml).toContain("World Clock &amp; Time Elapsed");
    expect(clerkHtml).toContain("Macro Plot / World Event");

    const charHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: turn1.id, agentKey: "char_1" }}
        bundle={bundle}
        onClose={() => {}}
      />
    );
    expect(charHtml).toContain("modal-panel agent-changes-modal-panel");
    expect(charHtml).toContain("modal-body agent-changes-modal-body");
    expect(charHtml).not.toContain("max-height:90vh");
    expect(charHtml).toContain('aria-expanded="true"');
    expect(charHtml).toContain("Arc Objective");
    expect(charHtml).toContain("Set");
    expect(charHtml).toContain("Disruption");
  });

  it("supports collapsed state (defaultOpen=false) while keeping headerMeta visible and omitting body", () => {
    const collapsedHtml = renderToStaticMarkup(
      <AgentModalCard
        icon={<span>*</span>}
        title="Scene Flags"
        headerMeta={<span className="badge">2 flags</span>}
        defaultOpen={false}
      >
        <div>SECRET_COLLAPSED_BODY_TEXT</div>
      </AgentModalCard>
    );
    expect(collapsedHtml).toContain('aria-expanded="false"');
    expect(collapsedHtml).toContain("Scene Flags");
    expect(collapsedHtml).toContain("2 flags");
    expect(collapsedHtml).not.toContain("agent-modal-card-body");
    expect(collapsedHtml).not.toContain("SECRET_COLLAPSED_BODY_TEXT");
  });

  it("enforces Flexbox shrink protection, word-wrap, inset focus ring, and mobile full-screen CSS rules", async () => {
    const fsSpec = "node:fs";
    const fs = (await import(/* @vite-ignore */ fsSpec)) as {
      readFileSync: (path: URL, encoding: "utf8") => string;
    };

    const telemetryCss = fs.readFileSync(
      new URL("../../styles/04f-agent-pills-and-telemetry.css", import.meta.url),
      "utf8"
    );
    expect(telemetryCss).toMatch(/\.agent-changes-modal-panel\s*>\s*\.modal-header\s*\{[^}]*flex-shrink:\s*0;/);
    expect(telemetryCss).toMatch(/\.agent-modal-card\s*\{[^}]*flex-shrink:\s*0;/);
    expect(telemetryCss).toMatch(/\.agent-changes-modal-body\s*\{[^}]*min-height:\s*0;[^}]*overflow-y:\s*auto;/);
    expect(telemetryCss).toMatch(/\.agent-modal-card-body\s*\{[^}]*overflow-wrap:\s*anywhere;/);
    expect(telemetryCss).toMatch(/\.agent-modal-card-toggle:focus-visible\s*\{[^}]*outline-offset:\s*-2px;/);
    expect(telemetryCss).toMatch(/\.agent-modal-card-toggle\[aria-expanded="false"\]\s*\{[^}]*border-bottom-color:\s*transparent;/);

    const mobileCss = fs.readFileSync(
      new URL("../../styles/15a-responsive-shell-and-mobile.css", import.meta.url),
      "utf8"
    );
    expect(mobileCss).toContain(".modal-panel.agent-changes-modal-panel");
  });

  it("resolves world_bundled exact IDs, historical truncated char_* IDs, snapshotted names, and POV labels", () => {
    const { bundle, turn1 } = makeBundleAndTurn();
    const veronika: CharacterRecord = {
      ...bundle.character_records!.char_1,
      id: "char_ab35d366b3",
      name: "Veronika Teesh",
      character_scope: "world_bundled",
      address_aliases: ["Vera"],
    };
    const persona: CharacterRecord = {
      ...bundle.character_records!.char_1,
      id: "char_bca7a6a260",
      name: "Jake",
      character_scope: "campaign_persona",
    };

    const richBundle: CampaignStateBundle = {
      ...bundle,
      campaign: {
        ...bundle.campaign,
        persona_character_id: persona.id,
        active_pov_actor_id: persona.id,
      },
      character_records: {
        ...bundle.character_records,
        [veronika.id]: veronika,
        [persona.id]: persona,
      },
    };
    const turnWithEvents: TurnNodeRecord = {
      ...turn1,
      post_turn: {
        ...turn1.post_turn!,
        character_deltas: {
          char_1: {
            ...turn1.post_turn!.character_deltas!.char_1,
            relational_events: [
              {
                target: "user",
                warmth_shift: "none",
                note: "Shared glance.",
              },
              {
                target: "char_ab35d366b",
                warmth_shift: "none",
                note: "The Dean's clinical observation.",
              },
              {
                target: "char_retired999",
                respect_shift: "mild_pos",
                note: "Former archivist.",
              },
            ],
            stance_updates: {
              [persona.id]: "Trusts his candor.",
            },
          },
        },
        character_names: {
          char_1: "Mira Vance",
          char_retired999: "Archivist Solen",
        },
      },
    };
    richBundle.all_turn_nodes = [turnWithEvents];
    richBundle.active_branch_turns = [turnWithEvents];

    const html = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: turnWithEvents.id, agentKey: "char_1" }}
        bundle={richBundle}
        onClose={() => {}}
      />
    );
    expect(html).toContain("Player (You)");
    expect(html).toContain("Veronika Teesh");
    expect(html).not.toContain("char_ab35d366b");
    expect(html).toContain("Archivist Solen");
    expect(html).toContain("Jake (You)");

    // Exact world_bundled ID and snapshotted-only truncated ID both resolve
    expect(resolveAgentTargetDisplayName("char_ab35d366b3", richBundle, turnWithEvents)).toBe(
      "Veronika Teesh"
    );
    const snapOnlyBundle: CampaignStateBundle = {
      ...richBundle,
      character_records: { char_1: bundle.character_records!.char_1 },
    };
    const snapOnlyTurn: TurnNodeRecord = {
      ...turnWithEvents,
      post_turn: {
        ...turnWithEvents.post_turn!,
        character_names: {
          char_1: "Mira Vance",
          char_ab35d366b3: "Veronika Teesh",
        },
      },
    };
    expect(resolveAgentTargetDisplayName("char_ab35d366b", snapOnlyBundle, snapOnlyTurn)).toBe(
      "Veronika Teesh"
    );

    // Ambiguous truncated prefix must NOT falsely match either character
    const ambiguousBundle: CampaignStateBundle = {
      ...richBundle,
      character_records: {
        ...richBundle.character_records,
        char_ab35d366b9: {
          ...veronika,
          id: "char_ab35d366b9",
          name: "Other Teesh",
        },
      },
    };
    expect(resolveAgentTargetDisplayName("char_ab35d366b", ambiguousBundle, turnWithEvents)).toBe(
      "char_ab35d366b"
    );
  });
});
