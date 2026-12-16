import { afterEach, describe, expect, it, vi } from "vitest";
import { streamCampaignTurn } from "../../api/stream";
import type {
  CampaignStateBundle,
  CampaignTurnDelta,
  TurnNodeRecord,
} from "../../types";
import {
  applyPhase5TurnDelta,
  preserveProseVarietySummary,
  slimTurnForFeed,
} from "../turnDelta";
import { turnRecordToTreeSummary } from "../turnTree";
import { classifyTurnWitnessMode } from "../povFeedHelpers";

function makeTurn(
  id: string,
  depth: number,
  parentId: string | null,
  worldTimestamp: string,
  pending = false,
): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: parentId,
    depth_index: depth,
    user_message: `Turn ${depth}`,
    actor_id: "char_1",
    raw_prose: `Prose ${depth}`,
    cognition: { recall: "", feeling: "Calm", valence: 0, arousal: 0.3, want: "Watch", plan: "Stay put" },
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
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    world_snapshot: {
      turn_id: id,
      active_location_id: "loc_1",
      world_timestamp: worldTimestamp,
      campaign_elapsed_minutes: depth * 5,
      scene_flags: [],
      visited_location_ids: ["loc_1"],
    },
    character_state: {
      turn_id: id,
      character_id: "char_1",
      current_location_id: "loc_1",
      mood_label: "Calm",
      valence: 0,
      arousal: 0.3,
      active_want: "Watch",
      active_plan: "Stay put",
      relationship_notes: {},
      inventory: [],
    },
    recalled_items: [],
    telemetry: { phase5_pending: pending } as any,
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makePrevBundle(turns: TurnNodeRecord[]): CampaignStateBundle {
  const leaf = turns[turns.length - 1];
  return {
    campaign: {
      id: "camp_1",
      name: "Test Campaign",
      world_id: "world_1",
      character_id: "char_1",
      active_leaf_turn_id: leaf.id,
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: turns,
    all_turn_nodes: turns,
    current_world_snapshot: leaf.world_snapshot,
    current_character_state: leaf.character_state!,
    character_states: { char_1: leaf.character_state! },
    character_records: {},
    present_character_ids: ["char_1"],
    active_location: {
      id: "loc_1",
      world_id: "world_1",
      name: "Cantina",
      description: "Main bar",
      summary: "A smoky frontier bar",
      environmental_tags: [],
      is_starting_location: true,
    },
    neighbor_locations: [],
    visible_locations: [],
    episodic_chunks: [],
  };
}

describe("Batch 4 turnDelta & streamCampaignTurn", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("patches an in-place provisional turn saved by onTurnSaved and reconstructs branch history on divergence", () => {
    const t0 = makeTurn("t0", 0, null, "Day 1, 10:00");
    const t1Saved = makeTurn("t1", 1, "t0", "Day 1, 10:05", true);
    const t1Final = makeTurn("t1", 1, "t0", "Day 1, 10:10", false);

    const prev = makePrevBundle([t0, t1Saved]);
    const delta: CampaignTurnDelta = {
      campaign: { ...prev.campaign, active_leaf_turn_id: "t1" },
      turn: t1Final,
      current_world_snapshot: t1Final.world_snapshot,
      current_character_state: t1Final.character_state!,
      character_states: { char_1: t1Final.character_state! },
      character_records: {},
      present_character_ids: ["char_1"],
      active_location: prev.active_location,
      neighbor_locations: [],
      visible_locations: [],
      episodic_chunks: [],
    };

    const next = applyPhase5TurnDelta(prev, {
      ...delta,
      prose_variety_summary: {
        overall_status: "mild",
        finding_count: 1,
        analyzed_turn_count: 4,
        lexical_diversity_mattr: 0.62,
        auto_mode_enabled: true,
        auto_sensitivity: "balanced",
        active_auto_hints: [],
        cooldown_hint_ids: [],
        snoozed_hint_ids: [],
      },
    });
    expect(next).not.toBeNull();
    expect(next!.prose_variety_summary?.overall_status).toBe("mild");
    expect(next!.prose_variety_summary?.auto_mode_enabled).toBe(true);
    expect(next!.active_branch_turns).toHaveLength(2);
    expect(next!.all_turn_nodes).toHaveLength(2);
    expect(next!.active_branch_turns[1].world_snapshot.world_timestamp).toBe("Day 1, 10:10");
    expect(next!.active_branch_turns[1].telemetry?.phase5_pending).toBe(false);
    expect(next!.current_world_snapshot.world_timestamp).toBe("Day 1, 10:10");

    // Swipe / divergent branch from t0 should rebuild [t0, t1b] cleanly while preserving t1 in all_turn_nodes
    const t1b = makeTurn("t1b", 1, "t0", "Day 1, 10:12", false);
    const swipeNext = applyPhase5TurnDelta(next, {
      ...delta,
      turn: t1b,
      current_world_snapshot: t1b.world_snapshot,
      current_character_state: t1b.character_state!,
    });
    expect(swipeNext!.active_branch_turns.map((t) => t.id)).toEqual(["t0", "t1b"]);
    expect(swipeNext!.all_turn_nodes.map((t) => t.id)).toEqual(["t0", "t1", "t1b"]);
    // Explicit null on delta must not wipe prev.prose_variety_summary
    const nullDeltaNext = applyPhase5TurnDelta(next, {
      ...delta,
      prose_variety_summary: null,
    });
    expect(nullDeltaNext!.prose_variety_summary?.overall_status).toBe("mild");

    // preserveProseVarietySummary keeps summary on same campaign + leaf when mutated bundle omits it
    const preserved = preserveProseVarietySummary(next, {
      ...next!,
      prose_variety_summary: null,
    });
    expect(preserved.prose_variety_summary?.overall_status).toBe("mild");

    // Do NOT carry summary across campaign or active leaf changes
    const diffLeaf = preserveProseVarietySummary(next, {
      ...next!,
      campaign: { ...next!.campaign, active_leaf_turn_id: "t_other" },
      prose_variety_summary: null,
    });
    expect(diffLeaf.prose_variety_summary).toBeNull();
    const diffCampaign = preserveProseVarietySummary(next, {
      ...next!,
      campaign: { ...next!.campaign, id: "camp_other" },
      prose_variety_summary: null,
    });
    expect(diffCampaign.prose_variety_summary).toBeNull();

    expect(applyPhase5TurnDelta(null, delta)).toBeNull();
  });

  it("fires onPhase5Complete once without double-firing onPhase4Complete", async () => {
    const encoder = new TextEncoder();
    const t0 = makeTurn("t0", 0, null, "Day 1, 10:00");
    const sseBody =
      `event: phase5_start\ndata: ${JSON.stringify({ event: "phase5_start", turn_id: "t0", roster: [] })}\n\n` +
      `event: phase5_complete\ndata: ${JSON.stringify({ turn: t0, state_delta: { ...makePrevBundle([t0]), turn: t0 } })}\n\n`;

    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode(sseBody));
        controller.close();
      },
    });
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    );

    const onPhase5Start = vi.fn();
    const onPhase5Complete = vi.fn();
    const onPhase4Start = vi.fn();
    const onPhase4Complete = vi.fn();

    await streamCampaignTurn(
      "camp_1",
      { user_message: "hi" } as any,
      { onPhase5Start, onPhase5Complete, onPhase4Start, onPhase4Complete },
    );

    expect(onPhase5Start).toHaveBeenCalledTimes(1);
    expect(onPhase5Complete).toHaveBeenCalledTimes(1);
    expect(onPhase4Start).not.toHaveBeenCalled();
    expect(onPhase4Complete).not.toHaveBeenCalled();
  });

  it("ignores SSE : keepalive comments interleaved before prose_delta and turn_saved", async () => {
    const encoder = new TextEncoder();
    const t1 = makeTurn("t1", 1, "t0", "Day 1, 10:05");
    const chunks = [
      ": keepalive\n\n",
      'event: prose_delta\ndata: {"delta":"Neon rain."}\n\n',
      ": keepalive\n\n",
      `event: turn_saved\ndata: ${JSON.stringify(t1)}\n\n`,
    ];
    let idx = 0;
    const stream = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (idx < chunks.length) {
          controller.enqueue(encoder.encode(chunks[idx++]));
        } else {
          controller.close();
        }
      },
    });
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    );

    const deltas: string[] = [];
    let savedId: string | null = null;
    await streamCampaignTurn(
      "camp_1",
      { user_message: "look around" } as any,
      {
        onProseDelta: (d) => deltas.push(d),
        onTurnSaved: (t) => {
          savedId = t.id;
        },
      },
    );

    expect(deltas.join("")).toBe("Neon rain.");
    expect(savedId).toBe("t1");
  });

  it("slimTurnForFeed retains minimal witness stubs (current_location_id, join_meta, in_transit) and turnRecordToTreeSummary preserves pov_actor_id", () => {
    const richTurn: TurnNodeRecord = {
      ...makeTurn("t_rich", 4, "t3", "Day 1, 10:20"),
      actor_id: "char_persona",
      pov_actor_id: "char_persona",
      character_states: {
        char_persona: {
          turn_id: "t_rich",
          character_id: "char_persona",
          current_location_id: "loc_bar",
          mood_label: "Tense",
          valence: -0.3,
          arousal: 0.7,
          active_want: "Secret want",
          active_plan: "Secret plan",
          relationship_notes: { char_viktor: "Distrusts" },
          inventory: [{ id: "i1", name: "Key", note: "", flags: [] }],
        },
        char_viktor: {
          turn_id: "t_rich",
          character_id: "char_viktor",
          current_location_id: "loc_bar",
          mood_label: "Alert",
          valence: 0.1,
          arousal: 0.5,
          active_want: "Hide",
          active_plan: "Slip away",
          relationship_notes: {},
          inventory: [],
          join_meta: {
            joined_at_turn_id: "t_rich",
            joined_at_depth: 4,
            join_location_id: "loc_bar",
            entry_mode: "arrived",
          },
          movement_plan: {
            mode: "manual",
            target_location_ids: ["loc_docks"],
            loop: false,
            dwell_minutes: 0,
            unit_speed_modifier: 1,
            known_secret_links: [],
            bypass_blocked_links: [],
            status: "moving",
            target_index: 0,
            waypoints: ["loc_bar", "loc_docks"],
            leg_elapsed_minutes: 2,
            dwell_remaining_minutes: 0,
            in_transit: true,
          },
        },
      },
    };

    const slimmed = slimTurnForFeed(richTurn);
    expect(slimmed.is_slim).toBe(true);
    expect(slimmed.character_state).toBeNull();
    expect(slimmed.recalled_items).toEqual([]);
    expect(slimmed.character_states?.char_persona).toEqual({
      turn_id: "t_rich",
      character_id: "char_persona",
      current_location_id: "loc_bar",
      mood_label: "",
      valence: 0,
      arousal: 0,
      active_want: "",
      active_plan: "",
      relationship_notes: {},
      inventory: [],
    });
    expect(slimmed.character_states?.char_viktor?.current_location_id).toBe("loc_bar");
    expect(slimmed.character_states?.char_viktor?.join_meta).toEqual(
      richTurn.character_states!.char_viktor.join_meta
    );
    expect(slimmed.character_states?.char_viktor?.movement_plan?.in_transit).toBe(true);
    // Witness classification stays identical on slimmed turns
    expect(classifyTurnWitnessMode(slimmed, "char_viktor", "char_persona")).toBe("unwitnessed");
    expect(classifyTurnWitnessMode(slimmed, "char_persona", "char_persona")).toBe("native");

    const summaryWithPov = turnRecordToTreeSummary(richTurn, true);
    expect(summaryWithPov.pov_actor_id).toBe("char_persona");
    expect(summaryWithPov.is_on_active_branch).toBe(true);

    const legacySummary = turnRecordToTreeSummary(
      { ...richTurn, pov_actor_id: undefined },
      false
    );
    expect(legacySummary.pov_actor_id).toBeNull();
  });
});
