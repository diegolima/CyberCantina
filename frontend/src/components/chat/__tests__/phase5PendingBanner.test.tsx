import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  TurnNodeRecord,
  WorldRecord,
} from "../../../types";
import { ChatStage } from "../../ChatStage";
import { resolveEffectiveTurnError } from "../chatHelpers";

const WORLD: WorldRecord = {
  id: "world_1",
  name: "Sector 9",
  global_rules: {
    genre: "Cyberpunk",
    tone: "Noir",
    setting_overview: "Rainy megacity",
    tech_or_magic_rules: "Cyberware",
    starting_timestamp: "2094-11-14 20:00",
  },
  containers: [],
  locations: [
    {
      id: "loc_1",
      world_id: "world_1",
      name: "Dock",
      summary: "Wet dock",
      description: "Neon lights on water.",
      environmental_tags: [],
      is_starting_location: true,
      is_hub: true,
      starting_message: "Waves lap the piling.",
    },
  ],
  edges: [],
  lore_nodes: [],
  media: [],
  pending_deletion: false,
  created_at: "2026-01-01T00:00:00Z",
};

const CHAR: CharacterRecord = {
  id: "char_1",
  world_id: "world_1",
  version: 1,
  name: "Tarek",
  tagline: "Officer",
  physical_appearance: "Jacket",
  core_persona: "Steady",
  communication_style: ["Direct"],
  quirks_flaws: ["Blunt"],
  moral_code: ["Check seals"],
  baseline_psyche: {
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.5,
    core_drive: "Duty",
    core_fear: "Leak",
    default_want: "Verify",
    default_plan: "Inspect",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "Ready.",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

function makeTurn(id: string, phase5Pending: boolean): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: null,
    depth_index: 1,
    user_message: "Status?",
    actor_id: CHAR.id,
    raw_prose: "All nominal.",
    cognition: {
      recall: "",
      feeling: "Alert",
      valence: 0.1,
      arousal: 0.5,
      want: "Verify",
      plan: "Inspect",
      skipped: false,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      active_speaker_id: CHAR.id,
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      character_rolls: {},
    },
    whispers: [],
    recalled_items: [],
    world_snapshot: {
      turn_id: id,
      active_location_id: "loc_1",
      world_timestamp: "2094-11-14 20:00",
      scene_flags: [],
      parties: [],
    },
    character_state: {
      turn_id: id,
      character_id: CHAR.id,
      current_location_id: "loc_1",
      mood_label: "Alert",
      valence: 0.1,
      arousal: 0.5,
      active_want: "Verify",
      active_plan: "Inspect",
      relationship_notes: {},
      equipped: [],
      inventory: [],
      unlocked_persona_keys: [],
      persona_knowledge_provenance: {},
    },
    character_states: {},
    telemetry: {
      overall_status: "healthy",
      total_prompt_tokens: 100,
      total_completion_tokens: 20,
      usage_source: "estimated",
      phase5_pending: phase5Pending,
      phases: {},
    },
    created_at: "2026-01-01T00:00:05Z",
  };
}

describe("CC-F4c persisted phase5_pending recovery banner", () => {
  it("surfaces persisted Retry State Sync banner when active leaf has phase5_pending=true after reload", () => {
    const pendingTurn = makeTurn("turn_pending", true);
    const resolved = resolveEffectiveTurnError(null, [pendingTurn], "turn_pending", false);
    expect(resolved.isPersistedPending).toBe(true);
    expect(resolved.error?.kind).toBe("turn_post_save");
    expect(resolved.error?.retryable).toBe(true);
    expect(resolved.error?.failedTurnId).toBe("turn_pending");

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Recovery Test",
        world_id: WORLD.id,
        character_id: CHAR.id,
        participant_character_ids: [CHAR.id],
        active_leaf_turn_id: "turn_pending",
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [pendingTurn],
      all_turn_nodes: [pendingTurn],
      current_world_snapshot: pendingTurn.world_snapshot,
      current_character_state: pendingTurn.character_state,
      active_location: WORLD.locations[0],
      neighbor_locations: [],
      visible_locations: [WORLD.locations[0]],
      episodic_chunks: [],
      present_character_ids: [CHAR.id],
    };

    const html = ReactDOMServer.renderToStaticMarkup(
      <ChatStage
        bundle={bundle}
        world={WORLD}
        character={CHAR}
        isStreaming={false}
        liveStream={null}
        streamError={null}
        onDismissStreamError={vi.fn()}
        onRetryPhase5={vi.fn()}
        onSendTurn={vi.fn()}
        onCheckoutTurn={vi.fn()}
      />
    );
    expect(html).toContain("Turn Finalization Error:");
    expect(html).toContain("Retry State Sync");
    expect(html).not.toContain('aria-label="Dismiss error"');
  });

  it("returns no banner when phase5_pending is false or turn pipeline is busy", () => {
    const cleanTurn = makeTurn("turn_clean", false);
    expect(resolveEffectiveTurnError(null, [cleanTurn], "turn_clean", false)).toEqual({
      error: null,
      isPersistedPending: false,
    });

    const pendingTurn = makeTurn("turn_pending", true);
    expect(resolveEffectiveTurnError(null, [pendingTurn], "turn_pending", true)).toEqual({
      error: null,
      isPersistedPending: false,
    });
  });
});
