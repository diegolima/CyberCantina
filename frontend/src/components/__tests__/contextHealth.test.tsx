import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  EpisodicChunkRecord,
  TurnNodeRecord,
  TurnTelemetry,
  WorldRecord,
} from "../../types";
import { ChatStage } from "../ChatStage";
import { ContextHealthPill } from "../chat/ContextHealthPill";
import { ContextHealthModal } from "../chat/ContextHealthModal";
import { ZoneBreakdownBar } from "../chat/ContextHealthZoneBar";
import { splitWorldClockDisplay } from "../chat/worldClockDisplay";
import {
  formatClassifierModeLabel,
  formatRoutingSourceLabel,
  hasMeaningfulRoutingData,
} from "../chat/routingHelpers";
import {
  buildActionableRecommendation,
  buildContextHealthTooltip,
  buildWitnessNameMap,
  formatCompactTokens,
  formatContextDroppedSummary,
  getMicroBarHeightPct,
  getScopedEpisodicChunks,
  resolveWitnessNames,
} from "../chat/contextHealthHelpers";

const SAMPLE_WARNING_TELEMETRY: TurnTelemetry = {
  overall_status: "warning",
  total_prompt_tokens: 14800,
  total_completion_tokens: 520,
  usage_source: "exact",
  phase5_pending: false,
  phases: {
    phase1_pre: {
      phase: "phase1_pre",
      status: "healthy",
      call_count: 1,
      peak_prompt_tokens: 1200,
      total_prompt_tokens: 1200,
      total_completion_tokens: 80,
      context_ceiling: 8192,
      peak_utilization_pct: 14.6,
      usage_source: "exact",
      truncated_output: false,
      calls: [
        {
          phase: "phase1_pre",
          label: "Pre-Turn Analysis",
          model: "gemma3:12b",
          provider_type: "ollama",
          prompt_tokens: 1200,
          completion_tokens: 80,
          usage_source: "exact",
          context_ceiling: 8192,
          finish_reason: "stop",
          retries: 0,
          duration_ms: 420,
        },
      ],
    },
    phase3_cognition: {
      phase: "phase3_cognition",
      status: "healthy",
      call_count: 1,
      peak_prompt_tokens: 2100,
      total_prompt_tokens: 2100,
      total_completion_tokens: 110,
      context_ceiling: 8192,
      peak_utilization_pct: 25.6,
      usage_source: "exact",
      truncated_output: false,
      calls: [],
    },
    phase4_prose: {
      phase: "phase4_prose",
      status: "warning",
      call_count: 1,
      peak_prompt_tokens: 9900,
      total_prompt_tokens: 9900,
      total_completion_tokens: 240,
      context_ceiling: 12288,
      peak_utilization_pct: 80.6,
      usage_source: "exact",
      dropped_summary: "2 working-memory turns dropped · 1 episodic chunk downgraded",
      cropped_summary: null,
      truncated_output: false,
      budget_report: {
        context_ceiling: 12288,
        reserved_output_tokens: 1024,
        safety_margin_tokens: 256,
        input_budget: 11008,
        zone1_tokens: 4600,
        zone2_tokens: 1400,
        zone3_tokens: 2200,
        zone4_tokens: 1700,
        total_zone3_turns_available: 8,
        dropped_zone3_turns: 2,
        trimmed_below_min_wm: false,
        total_zone2_chunks_available: 3,
        downgraded_zone2_chunks: 1,
        dropped_zone2_chunks: 0,
        base_exceeds_budget: false,
        estimated_cropped_tokens: 0,
      },
      calls: [],
    },
    phase5_clerk: {
      phase: "phase5_clerk",
      status: "healthy",
      call_count: 2,
      peak_prompt_tokens: 1600,
      total_prompt_tokens: 1600,
      total_completion_tokens: 90,
      context_ceiling: 8192,
      peak_utilization_pct: 19.5,
      usage_source: "exact",
      truncated_output: false,
      calls: [],
    },
  },
};

const SAMPLE_CRITICAL_TELEMETRY: TurnTelemetry = {
  ...SAMPLE_WARNING_TELEMETRY,
  overall_status: "critical",
  phases: {
    ...SAMPLE_WARNING_TELEMETRY.phases,
    phase4_prose: {
      ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
      status: "critical",
      peak_prompt_tokens: 12500,
      peak_utilization_pct: 101.7,
      cropped_summary: "~480 tok overflow (Zone 1+4 exceeded budget)",
      budget_report: {
        ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
        base_exceeds_budget: true,
        estimated_cropped_tokens: 480,
      },
    },
  },
};

describe("contextHealthHelpers", () => {
  it("formats compact tokens and micro-bar heights safely", () => {
    expect(formatCompactTokens(8192)).toBe("8,192");
    expect(formatCompactTokens(12288)).toBe("12.3k");
    expect(getMicroBarHeightPct(null)).toBe(18);
    expect(getMicroBarHeightPct(SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!)).toBe(81);
  });

  it("builds tooltips and actionable recommendations for warning and critical states", () => {
    expect(buildContextHealthTooltip(null)).toContain("No turn telemetry yet");
    expect(buildContextHealthTooltip(SAMPLE_WARNING_TELEMETRY)).toContain("Warning");
    expect(buildContextHealthTooltip(SAMPLE_WARNING_TELEMETRY)).toContain("2 working-memory turns dropped (6 kept)");

    // Retroactive historical turn (stale dropped_summary without kept count) reconstructs from budget_report
    expect(
      formatContextDroppedSummary(SAMPLE_WARNING_TELEMETRY.phases.phase4_prose)
    ).toBe("2 working-memory turns dropped (6 kept) · 1 episodic chunk downgraded");

    // Zero-available guard omits bogus "(0 kept)" while all-dropped (total == dropped > 0) shows "(0 kept)"
    expect(
      formatContextDroppedSummary({
        ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
        budget_report: {
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 0,
          dropped_zone3_turns: 2,
          total_zone2_chunks_available: 1,
          dropped_zone2_chunks: 1,
          downgraded_zone2_chunks: 0,
        },
      })
    ).toBe("2 working-memory turns dropped · 1 episodic chunk dropped (0 kept)");

    // Fallback to dropped_summary when budget_report is absent
    expect(
      formatContextDroppedSummary({
        ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
        budget_report: null,
        dropped_summary: "legacy summary",
      })
    ).toBe("legacy summary");

    // Negative cases: null summary, dropped > total > 0, and singular unit
    expect(formatContextDroppedSummary(null)).toBeNull();
    expect(
      formatContextDroppedSummary({
        ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
        budget_report: {
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 1,
          dropped_zone3_turns: 3,
          total_zone2_chunks_available: 1,
          dropped_zone2_chunks: 2,
          downgraded_zone2_chunks: 0,
        },
      })
    ).toBe("3 working-memory turns dropped · 2 episodic chunks dropped");
    expect(
      formatContextDroppedSummary({
        ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
        budget_report: {
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 2,
          dropped_zone3_turns: 1,
          total_zone2_chunks_available: 0,
          dropped_zone2_chunks: 0,
          downgraded_zone2_chunks: 0,
        },
      })
    ).toBe("1 working-memory turn dropped (1 kept)");

    expect(buildActionableRecommendation(null)).toBeNull();
    expect(buildActionableRecommendation(SAMPLE_WARNING_TELEMETRY)).toContain("trimmed");
    expect(buildActionableRecommendation(SAMPLE_CRITICAL_TELEMETRY)).toContain("Zone 1");
  });
});

describe("ContextHealthPill & ContextHealthModal SSR rendering", () => {
  it("renders Idle pill when telemetry is null and pending pulse when phase5_pending is true", () => {
    const idleHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthPill telemetry={null} onClick={() => {}} />,
    );
    expect(idleHtml).toContain("context-health-idle");
    expect(idleHtml).toContain("Idle");

    const pendingHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthPill
        telemetry={{ ...SAMPLE_WARNING_TELEMETRY, phase5_pending: true }}
        onClick={() => {}}
      />,
    );
    expect(pendingHtml).toContain("context-health-warning");
    expect(pendingHtml).toContain("is-pending");
  });

  it("renders all 4 phase bars, Zone 1-4 breakdown, drop/crop callouts, and settings button in modal", () => {
    const warnHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        onOpenSettings={() => {}}
        initialExpandedPhases={{ phase1_pre: true }}
      />,
    );
    expect(warnHtml).toContain("modal-panel context-health-modal");
    expect(warnHtml).not.toContain("modal-card");
    expect(warnHtml).toContain("context-health-close-btn");
    expect(warnHtml).toContain("context-health-settings-btn");
    expect(warnHtml).toContain("Phase 1 — Pre-Turn");
    expect(warnHtml).toContain("Phase 3 — Cognition");
    expect(warnHtml).toContain("Phase 4 — Prose");
    expect(warnHtml).toContain("Phase 5 — Clerk");
    expect(warnHtml).toContain("2 working-memory turns dropped (6 kept)");
    expect(warnHtml).toContain("Zone 1 Static");
    expect(warnHtml).toContain("Zone 2 Episodic (3 chunks)");
    expect(warnHtml).toContain("Zone 3 Working Mem (6/8 turns)");
    expect(warnHtml).toContain("Open Model Settings");
    expect(warnHtml).toContain("<th>Time</th>");
    expect(warnHtml).toContain("420ms");

    const critHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_CRITICAL_TELEMETRY}
        turnDepth={6}
        onOpenSettings={() => {}}
      />,
    );
    expect(critHtml).toContain("Critical");
    expect(critHtml).toContain("~480 tok overflow");
    expect(critHtml).toContain("is-overflow");
  });

  it("renders 4 tabs in ContextHealthModal including Turn #0 diagnostics, historical Scene & Recall, Episodic Memory, and Lore Index", () => {
    const world: WorldRecord = {
      id: "world_1",
      name: "Night City",
      global_rules: {
        genre: "Cyberpunk",
        tone: "Gritty",
        tech_or_magic_rules: "Cyberware",
        setting_overview: "Neon rain.",
        starting_timestamp: "2094-11-14 23:00",
      },
      lore_nodes: [
        {
          id: "w_public",
          world_id: "world_1",
          title: "Arasaka Pier",
          category: "faction",
          content: "Corporate docks.",
          entity_tags: ["arasaka"],
        },
        {
          id: "w_secret",
          world_id: "world_1",
          title: "Blackwall Backdoor",
          category: "secret",
          content: "Encrypted tunnel.",
          entity_tags: ["net"],
        },
      ],
      containers: [],
      locations: [
        {
          id: "loc_1",
          world_id: "world_1",
          is_starting_location: true,
          is_entry_exit: true,
          name: "Afterlife Bar",
          summary: "Dim booth",
          description: "Chrome stools.",
          environmental_tags: [],
          lore_nodes: [],
        },
      ],
      edges: [],
      created_at: "2026-10-01T00:00:00Z",
    };
    const char: CharacterRecord = {
      id: "char_1",
      world_id: "world_1",
      name: "Kira",
      tagline: "Netrunner",
      core_persona: "Sharp.",
      communication_style: ["Terse"],
      quirks_flaws: [],
      distinctive_features: [],
      moral_code: ["No betrayals"],
      initial_message: "Keep your head down.",
      voice_anchors: [],
      baseline_psyche: {
        mood_label: "alert",
        valence: 0.0,
        arousal: 0.4,
        core_drive: "Survive",
        core_fear: "Ice",
        default_want: "Jack in",
        default_plan: "Watch doors",
        temperament: {
          archetype: "paranoiac",
          relational_inertia: 0.65,
          negativity_ratio: 5.0,
          theta_pos_base: 0.16,
          theta_neg_base: -0.1,
          composure_resilience: 0.65,
        },
      },
      equipped: [],
      inventory: [],
      memory_shards: [
        {
          id: "shard_1",
          title: "Dock Deal",
          content: "Met Fixer at midnight.",
          keywords: ["dock", "fixer"],
          emotional_weight: 0.8,
          significance: "revelation",
        },
      ],
      portraits: {},
      gallery: [],
      tags: [],
      creator: "test",
      creator_notes: "",
      version: 1,
      created_at: "2026-10-01T00:00:00Z",
    };
    const t1: TurnNodeRecord = {
      id: "turn_1",
      campaign_id: "camp_1",
      parent_turn_id: "turn_0",
      depth_index: 1,
      user_message: "Scan the room.",
      actor_id: "char_1",
      raw_prose: "Sparks fly.",
      cognition: {
        recall: "Dock meeting.",
        feeling: "alert",
        valence: 0,
        arousal: 0.4,
        want: "Jack in",
        plan: "stay put",
      },
      pre_turn: {
        user_sentiment: "curious",
        subtext_interpretation: "checking surroundings",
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
      recalled_items: [
        {
          id: "w_public",
          source_type: "lore",
          title: "Arasaka Pier",
          content: "Corporate docks.",
          score: 0.91,
        },
      ],
      world_snapshot: {
        turn_id: "turn_1",
        world_timestamp: "2094-11-14 23:10",
        active_location_id: "loc_1",
        scene_flags: ["power_flicker"],
        revealed_lore_ids: [],
      },
      character_state: {
        turn_id: "turn_1",
        character_id: "char_1",
        current_location_id: "loc_1",
        mood_label: "alert",
        valence: 0,
        arousal: 0.4,
        active_want: "Jack in",
        active_plan: "Watch doors",
        inventory: [],
        relationship_notes: {},
      },
      created_at: "2026-10-01T00:01:00Z",
    };
    const t2: TurnNodeRecord = {
      ...t1,
      id: "turn_2",
      parent_turn_id: "turn_1",
      depth_index: 2,
      recalled_items: [],
      world_snapshot: {
        ...t1.world_snapshot,
        turn_id: "turn_2",
        world_timestamp: "2094-11-14 23:25",
        scene_flags: ["power_flicker", "alarm_armed"],
      },
    };
    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Neon Rain",
        world_id: "world_1",
        character_id: "char_1",
        active_leaf_turn_id: "turn_2",
        world_settings: { describe_on_first_visit: true, unlock_lore: false },
        created_at: "2026-10-01T00:00:00Z",
      },
      active_location: world.locations[0],
      neighbor_locations: [],
      present_character_ids: ["char_1"],
      current_world_snapshot: t2.world_snapshot,
      current_character_state: t2.character_state!,
      active_branch_turns: [t1, t2],
      all_turn_nodes: [t1, t2],
      visible_locations: world.locations,
      episodic_chunks: [],
    };

    // Turn #0 idle state still exposes all 4 tabs
    const turn0Html = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={null}
        bundle={bundle}
        world={world}
        characters={[char]}
      />
    );
    expect(turn0Html).toContain("Telemetry");
    expect(turn0Html).toContain("Scene &amp; Recall");
    expect(turn0Html).toContain("Episodic Memory");
    expect(turn0Html).toContain("Lore Index");
    expect(turn0Html).toContain("No turn telemetry recorded yet.");

    // Historical Turn #1 inspection shows Turn #1's flags & recalled items
    const histSceneHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={1}
        bundle={bundle}
        world={world}
        characters={[char]}
        inspectedTurn={t1}
        initialTab="scene_recall"
      />
    );
    expect(histSceneHtml).toContain("Recalled on Turn #1 (1)");
    expect(histSceneHtml).toContain("power_flicker");
    expect(histSceneHtml).not.toContain("alarm_armed");
    expect(histSceneHtml).toContain("Arasaka Pier");

    // Lore Index tab hides unrevealed secret when GM Mode is OFF
    const playerLoreHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={null}
        bundle={bundle}
        world={world}
        characters={[char]}
        initialTab="lore_index"
      />
    );
    expect(playerLoreHtml).toContain("Arasaka Pier");
    expect(playerLoreHtml).toContain("Dock Deal");
    expect(playerLoreHtml).not.toContain("Blackwall Backdoor");

    // World clock display splitter & streaming colon blink
    expect(splitWorldClockDisplay("2094-11-14 23:15")).toEqual({
      prefix: "2094-11-14 23",
      datePrefix: "2094-11-14 ",
      hourDigits: "23",
      colon: ":",
      suffix: "15",
    });
    expect(splitWorldClockDisplay("2094-11-14T08:05:30")).toEqual({
      prefix: "2094-11-14T08",
      datePrefix: "2094-11-14T",
      hourDigits: "08",
      colon: ":",
      suffix: "05:30",
    });
    expect(splitWorldClockDisplay("3rd Moon of Frost")).toBeNull();
    expect(splitWorldClockDisplay("Day 4 (+15m)")).toBeNull();

    const streamingStageHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatStage
        bundle={bundle}
        world={world}
        character={char}
        isStreaming={true}
        liveStream={null}
        onSendTurn={() => {}}
        onCheckoutTurn={() => {}}
      />
    );
    expect(streamingStageHtml).toContain("stage-clock-colon--blinking");
  });

  it("scopes Episodic Memory chunks to historical turns and renders diagnostic cards with witnesses and salience", () => {
    const t0: TurnNodeRecord = {
      id: "t0",
      campaign_id: "camp_ep",
      parent_turn_id: null,
      depth_index: 0,
      user_message: "",
      actor_id: "char_1",
      raw_prose: "Opening.",
      cognition: { recall: "", feeling: "calm", valence: 0, arousal: 0.2, want: "", plan: "" },
      pre_turn: {
        user_sentiment: "calm",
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
      recalled_items: [],
      world_snapshot: {
        turn_id: "t0",
        world_timestamp: "2094-11-14 23:00",
        active_location_id: "loc_1",
        scene_flags: [],
        revealed_lore_ids: [],
      },
      character_state: {
        turn_id: "t0",
        character_id: "char_1",
        current_location_id: "loc_1",
        mood_label: "calm",
        valence: 0,
        arousal: 0.2,
        active_want: "",
        active_plan: "",
        inventory: [],
        relationship_notes: {},
      },
      created_at: "2026-10-01T00:00:00Z",
    };
    const t1: TurnNodeRecord = { ...t0, id: "t1", parent_turn_id: "t0", depth_index: 1 };
    const t2: TurnNodeRecord = { ...t0, id: "t2", parent_turn_id: "t1", depth_index: 2 };
    const t3: TurnNodeRecord = { ...t0, id: "t3", parent_turn_id: "t2", depth_index: 3 };
    const t4: TurnNodeRecord = { ...t0, id: "t4", parent_turn_id: "t3", depth_index: 4 };

    const chunk1: EpisodicChunkRecord = {
      id: "ep_1",
      campaign_id: "camp_ep",
      start_turn_depth: 0,
      end_turn_depth: 1,
      leaf_turn_id: "t2",
      title: "Pier Contact",
      summary_text: "Kira and Deckard traded keys at the pier.",
      keywords: ["pier", "keys"],
      witness_character_ids: ["char_1", "persona_1", "char_1"],
      salience_score: 9,
      created_at: "2026-10-01T00:02:00Z",
    };
    const chunk2: EpisodicChunkRecord = {
      id: "ep_2",
      campaign_id: "camp_ep",
      start_turn_depth: 2,
      end_turn_depth: 3,
      leaf_turn_id: "t4",
      title: "Vault Breach",
      summary_text: "Alarm tripped inside the vault.",
      keywords: ["vault"],
      witness_character_ids: ["char_1"],
      salience_score: 5,
      created_at: "2026-10-01T00:04:00Z",
    };
    const fallbackChunk: EpisodicChunkRecord = {
      id: "ep_fallback",
      campaign_id: "camp_ep",
      start_turn_depth: 0,
      end_turn_depth: 1,
      leaf_turn_id: "missing_turn_id",
      summary_text: "Fallback span check.",
      created_at: "2026-10-01T00:01:00Z",
    };

    const charKira: CharacterRecord = {
      id: "char_1",
      world_id: "world_1",
      name: "Kira",
      tagline: "Netrunner",
      core_persona: "Sharp.",
      communication_style: [],
      quirks_flaws: [],
      distinctive_features: [],
      moral_code: [],
      initial_message: "",
      voice_anchors: [],
      baseline_psyche: {
        mood_label: "calm",
        valence: 0,
        arousal: 0.2,
        core_drive: "",
        core_fear: "",
        default_want: "",
        default_plan: "",
      },
      equipped: [],
      inventory: [],
      memory_shards: [],
      portraits: {},
      gallery: [],
      tags: [],
      creator: "test",
      creator_notes: "",
      version: 1,
      created_at: "2026-10-01T00:00:00Z",
    };

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_ep",
        name: "Pier Run",
        world_id: "world_1",
        character_id: "char_1",
        persona_id: "persona_1",
        persona_snapshot: {
          id: "persona_1",
          owner_id: "user_1",
          name: "Deckard",
          age_is_secret: false,
          equipped: [],
          inventory: [],
          lore_entries: [],
          created_at: "2026-10-01T00:00:00Z",
          updated_at: "2026-10-01T00:00:00Z",
        },
        active_leaf_turn_id: "t4",
        created_at: "2026-10-01T00:00:00Z",
      },
      active_location: {
        id: "loc_1",
        world_id: "world_1",
        is_starting_location: true,
        name: "Pier 9",
        summary: "Foggy docks",
        description: "Rust and rain.",
        environmental_tags: [],
        lore_nodes: [],
      },
      neighbor_locations: [],
      visible_locations: [],
      current_world_snapshot: t4.world_snapshot,
      current_character_state: t4.character_state!,
      active_branch_turns: [t0, t1, t2, t3, t4],
      all_turn_nodes: [t0, t1, t2, t3, t4],
      episodic_chunks: [chunk2, chunk1],
    };

    // Pure helper unit assertions
    const fullScope = getScopedEpisodicChunks(bundle, t4, false);
    expect(fullScope.chunks.map((c) => c.id)).toEqual(["ep_1", "ep_2"]);
    expect(fullScope.laterChunksCount).toBe(0);

    // At Turn #1, chunk1 (leaf_turn_id = t2) did NOT exist yet even though end_turn_depth=1
    const atTurn1 = getScopedEpisodicChunks(bundle, t1, true);
    expect(atTurn1.chunks).toEqual([]);
    expect(atTurn1.laterChunksCount).toBe(2);

    // At Turn #2, chunk1 (leaf_turn_id = t2) exists; chunk2 (leaf_turn_id = t4) does not
    const atTurn2 = getScopedEpisodicChunks(bundle, t2, true);
    expect(atTurn2.chunks.map((c) => c.id)).toEqual(["ep_1"]);
    expect(atTurn2.laterChunksCount).toBe(1);

    // Fallback when leaf_turn_id is absent from active_branch_turns
    const fallbackScope = getScopedEpisodicChunks(
      { ...bundle, episodic_chunks: [fallbackChunk] },
      t1,
      true,
    );
    expect(fallbackScope.chunks.map((c) => c.id)).toEqual(["ep_fallback"]);

    const witnessMap = buildWitnessNameMap(bundle, [charKira]);
    expect(resolveWitnessNames(chunk1.witness_character_ids, witnessMap)).toEqual([
      "Kira",
      "Deckard",
    ]);

    // SSR: latest branch view
    const latestHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={null}
        bundle={bundle}
        characters={[charKira]}
        memoryConfig={{ working_memory_turns: 12, episodic_chunk_size: 6 }}
        initialTab="episodic_memory"
        onOpenMechanicsHelp={() => {}}
      />
    );
    expect(latestHtml).toContain("Pier Contact");
    expect(latestHtml).toContain("Vault Breach");
    expect(latestHtml).toContain("Turns 0–1");
    expect(latestHtml).toContain("Salience 9/10");
    expect(latestHtml).toContain("Kira");
    expect(latestHtml).toContain("Deckard");
    expect(latestHtml).toContain("pier");
    expect(latestHtml).toContain("WM 12 / chunk 6");
    expect(latestHtml).toContain("Learn about How the AI Remembers (3-Tier Memory)");

    // SSR: historical Turn #2 scopes out chunk2 and surfaces later-chunks notice
    const histHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={null}
        turnDepth={2}
        bundle={bundle}
        characters={[charKira]}
        inspectedTurn={t2}
        initialTab="episodic_memory"
      />
    );
    expect(histHtml).toContain("Pier Contact");
    expect(histHtml).not.toContain("Vault Breach");
    expect(histHtml).toContain("1 later chunk exists on this branch");

    // SSR: empty state cites memoryConfig
    const emptyHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={null}
        bundle={{ ...bundle, episodic_chunks: [] }}
        characters={[charKira]}
        memoryConfig={{ working_memory_turns: 12, episodic_chunk_size: 6 }}
        initialTab="episodic_memory"
      />
    );
    expect(emptyHtml).toContain("No episodic summaries yet.");
    expect(emptyHtml).toContain("exceeds 12 turns");
    expect(emptyHtml).toContain("oldest 6 turns");
  });

  it("renders prompt-cache summary stat, phase badge, and per-call Cache column when cache tokens exist", () => {
    const cachedTelemetry: TurnTelemetry = {
      ...SAMPLE_WARNING_TELEMETRY,
      phases: {
        ...SAMPLE_WARNING_TELEMETRY.phases,
        phase4_prose: {
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!,
          calls: [
            {
              ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.calls[0],
              cache_read_tokens: 7400,
              cache_creation_tokens: 1200,
            },
          ],
        },
      },
    };
    const html = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={cachedTelemetry}
        turnDepth={4}
        initialExpandedPhases={{ phase4_prose: true }}
      />
    );
    expect(html).toContain("Prompt Cache");
    expect(html).toContain("7.4k read · 1.2k written");
    expect(html).toContain("cache: 7.4k read · 1.2k written");
    expect(html).toContain("<th>Cache</th>");
    expect(html).toContain(">7.4k read · 1.2k written</td>");
  });

  it("gates the Context Health Routing tab and renders score bars, classifier metadata, sticky preemption, and slim Telemetry banner", () => {
    expect(hasMeaningfulRoutingData(null)).toBe(false);
    expect(hasMeaningfulRoutingData({
      source: "primary",
      rule_id: null,
      rule_name: null,
      scope: "actor_only",
      confidence: null,
      reason: "",
      sticky_cooldown_remaining: 0,
      fallback_triggered: false,
      actor_model: "primary-actor",
      clerk_swapped: false,
    })).toBe(false);
    expect(hasMeaningfulRoutingData({
      source: "chapter_default",
      rule_id: null,
      rule_name: null,
      scope: "actor_only",
      confidence: null,
      reason: "",
      sticky_cooldown_remaining: 0,
      fallback_triggered: false,
      actor_model: "chapter-writer-24b",
      clerk_swapped: false,
    })).toBe(true);
    expect(formatRoutingSourceLabel("chapter_default")).toBe("Chapter Model");
    expect(formatClassifierModeLabel("phase1_piggyback")).toBe("Phase 1 Piggyback");

    // Off + no routing data -> 4 tabs only (Routing tab hidden)
    const noRoutingHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={3}
        routingConfig={{ enabled: false, rules: [] }}
      />
    );
    expect(noRoutingHtml).not.toContain('aria-label="Context Health sections" role="tablist"');
    expect(noRoutingHtml).not.toContain(">Routing<");

    // Rich routing diagnostics -> 5 tabs visible, Routing tab renders scores + threshold + preemption + classifier meta
    const routedTurn: TurnNodeRecord = {
      id: "t_routed",
      campaign_id: "camp_rt",
      parent_turn_id: null,
      depth_index: 5,
      user_message: "Draw closer by the brazier.",
      actor_id: "char_1",
      raw_prose: "Sparks drift upward.",
      cognition: { recall: "", feeling: "warm", valence: 0.4, arousal: 0.5, want: "", plan: "" },
      pre_turn: {
        user_sentiment: "warm",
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
      recalled_items: [],
      world_snapshot: {
        turn_id: "t_routed",
        world_timestamp: "2094-11-14 23:05",
        active_location_id: "loc_1",
        scene_flags: [],
        revealed_lore_ids: [],
      },
      character_state: {
        turn_id: "t_routed",
        character_id: "char_1",
        current_location_id: "loc_1",
        mood_label: "warm",
        valence: 0.4,
        arousal: 0.5,
        active_want: "",
        active_plan: "",
        inventory: [],
        relationship_notes: {},
      },
      created_at: "2026-12-01T00:00:00Z",
      telemetry: SAMPLE_WARNING_TELEMETRY,
      routing: {
        source: "classifier_phase1",
        rule_id: "r_mature",
        rule_name: "Mature / Intimate",
        scope: "actor_and_clerk",
        confidence: 0.88,
        reason: "Explicit romantic intimacy.",
        sticky_cooldown_remaining: 2,
        fallback_triggered: false,
        actor_model: "spicy-24b",
        actor_provider_name: "Home GPU",
        actor_provider_color: "purple",
        clerk_swapped: true,
        classifier_mode: "phase1_piggyback",
        classifier_model: "gemma3:12b",
        classifier_latency_ms: 195,
        sticky_preemption_blocked_rule_name: "Gritty Violence",
        classification_scores: [
          {
            rule_id: "r_mature",
            rule_name: "Mature / Intimate",
            confidence: 0.88,
            threshold: 0.7,
            strict: false,
            passed: true,
            reason: "Explicit romantic intimacy.",
          },
          {
            rule_id: "r_gritty",
            rule_name: "Gritty Violence",
            confidence: 0.42,
            threshold: 0.75,
            strict: false,
            passed: false,
            reason: "Tension without graphic injury.",
          },
        ],
      },
    };

    const routingTabHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        inspectedTurn={routedTurn}
        routingConfig={{ enabled: false, rules: [] }}
        initialTab="routing"
      />
    );
    expect(routingTabHtml).toContain("Routing");
    expect(routingTabHtml).toContain("Mature / Intimate");
    expect(routingTabHtml).toContain("Gritty Violence");
    expect(routingTabHtml).toContain("88%");
    expect(routingTabHtml).toContain("Threshold: 70%");
    expect(routingTabHtml).toContain("Phase 1 Piggyback");
    expect(routingTabHtml).toContain("gemma3:12b");
    expect(routingTabHtml).toContain("195ms");
    expect(routingTabHtml).toContain("Strict sticky cooldown stayed locked");

    // Telemetry tab renders slim summary card + View Routing link instead of verbose banner
    const telemetrySlimHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        inspectedTurn={routedTurn}
        routingConfig={{ enabled: true, rules: [] }}
        initialTab="telemetry"
      />
    );
    expect(telemetrySlimHtml).toContain("View Routing");
    expect(telemetrySlimHtml).toContain("Mature / Intimate");

    // initialTab="routing" falls back to Telemetry tab panel when routing is off & turn has no routing diagnostics
    const unroutedTurn: TurnNodeRecord = {
      ...routedTurn,
      id: "t_unrouted",
      routing: {
        source: "primary",
        rule_id: null,
        rule_name: null,
        scope: "actor_only",
        confidence: null,
        reason: "",
        sticky_cooldown_remaining: 0,
        fallback_triggered: false,
        actor_model: "primary-actor",
        clerk_swapped: false,
        classifier_mode: null,
        classification_scores: [],
      },
    };
    const fallbackHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        inspectedTurn={unroutedTurn}
        routingConfig={{ enabled: false, rules: [] }}
        initialTab="routing"
      />
    );
    expect(fallbackHtml).not.toContain('id="context-health-tab-routing"');
    expect(fallbackHtml).toContain('aria-labelledby="context-health-tab-telemetry"');

    // Skipped classifier empty state & legacy empty scores state
    const skippedTurn: TurnNodeRecord = {
      ...routedTurn,
      id: "t_skipped",
      routing: {
        source: "fast_trigger",
        rule_id: "r_mature",
        rule_name: "Mature / Intimate",
        scope: "actor_only",
        confidence: 1,
        reason: "Keyword match.",
        sticky_cooldown_remaining: 2,
        fallback_triggered: false,
        actor_model: "spicy-24b",
        clerk_swapped: false,
        classifier_mode: "skipped",
        classification_scores: [],
      },
    };
    const skippedHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        inspectedTurn={skippedTurn}
        routingConfig={{ enabled: true, rules: [] }}
        initialTab="routing"
      />
    );
    expect(skippedHtml).toContain("Classifier was skipped for this turn");

    const legacyRoutedTurn: TurnNodeRecord = {
      ...routedTurn,
      id: "t_legacy",
      routing: {
        source: "classifier_standalone",
        rule_id: "r_mature",
        rule_name: "Mature / Intimate",
        scope: "actor_only",
        confidence: 0.9,
        reason: "Legacy turn.",
        sticky_cooldown_remaining: 1,
        fallback_triggered: false,
        actor_model: "spicy-24b",
        clerk_swapped: false,
        classifier_mode: null,
        classification_scores: [],
      },
    };
    const legacyHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={SAMPLE_WARNING_TELEMETRY}
        turnDepth={5}
        inspectedTurn={legacyRoutedTurn}
        routingConfig={{ enabled: true, rules: [] }}
        initialTab="routing"
      />
    );
    expect(legacyHtml).toContain("No per-rule classification scores recorded.");
  });

  it("renders ZoneBreakdownBar turn/chunk counts including 0/N kept when zone3_tokens is 0 and respects zero-total guard", () => {
    const zeroTokensHtml = ReactDOMServer.renderToStaticMarkup(
      <ZoneBreakdownBar
        report={{
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          zone3_tokens: 0,
          total_zone3_turns_available: 8,
          dropped_zone3_turns: 8,
          total_zone2_chunks_available: 2,
          dropped_zone2_chunks: 1,
        }}
        completionTokens={200}
      />
    );
    expect(zeroTokensHtml).toContain("Zone 3 Working Mem (0/8 turns)");
    expect(zeroTokensHtml).toContain("Zone 2 Episodic (1/2 chunks)");

    const zeroAvailHtml = ReactDOMServer.renderToStaticMarkup(
      <ZoneBreakdownBar
        report={{
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 0,
          dropped_zone3_turns: 2,
          total_zone2_chunks_available: 0,
          dropped_zone2_chunks: 1,
        }}
        completionTokens={200}
      />
    );
    expect(zeroAvailHtml).not.toContain("0/0");
    expect(zeroAvailHtml).toContain("Zone 3 Working Mem:");
    expect(zeroAvailHtml).toContain("Zone 2 Episodic:");

    // Negative inputs (dropped > total, negative, or missing/undefined in legacy JSON) never produce NaN or negative counts
    const malformedHtml = ReactDOMServer.renderToStaticMarkup(
      <ZoneBreakdownBar
        report={{
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 1,
          dropped_zone3_turns: 3,
          total_zone2_chunks_available: 4,
          dropped_zone2_chunks: undefined as unknown as number,
        }}
        completionTokens={200}
      />
    );
    expect(malformedHtml).not.toContain("NaN");
    expect(malformedHtml).not.toContain("-2/");
    expect(malformedHtml).toContain("Zone 3 Working Mem:");

    const negativeDroppedHtml = ReactDOMServer.renderToStaticMarkup(
      <ZoneBreakdownBar
        report={{
          ...SAMPLE_WARNING_TELEMETRY.phases.phase4_prose!.budget_report!,
          total_zone3_turns_available: 4,
          dropped_zone3_turns: -1,
        }}
        completionTokens={200}
      />
    );
    expect(negativeDroppedHtml).toContain("Zone 3 Working Mem:");
    expect(negativeDroppedHtml).not.toContain("(5 ");
  });
});
