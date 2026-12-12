import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  CampaignTurnDelta,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  TurnNodeRecord,
  WorldStateSnapshot,
} from "../../types";
import { ChapterCard } from "../chat/ChapterCard";
import { ChatStage } from "../ChatStage";
import { computeTurnTotalCostUsd } from "../chat/proseTelemetryHelpers";
import { TurnCard } from "../chat/TurnCard";
import { TurnPreTurnBadges } from "../chat/turnCard/TurnPreTurnBadges";
import { groupBranchTurnsByChapters } from "../story/chapterHelpers";
import { buildStoryMajorEvents } from "../story/storyMajorEvents";
import {
  applyPhase5TurnDelta,
  applyProvisionalTurnSaved,
  slimTurnForFeed,
} from "../../utils/turnDelta";
import { turnRecordToTreeSummary } from "../../utils/turnTree";

const LOC_QUAY: LocationNode = {
  id: "loc-quay",
  world_id: "w-1",
  name: "Sluice Quay",
  summary: "Rainy canal.",
  description: "Neon wet concrete.",
  environmental_tags: ["wet"],
  is_starting_location: true,
  lore_nodes: [],
  ui_x: 0,
  ui_y: 0,
  is_visited: true,
};

const CHAR_KIRA: CharacterRecord = {
  id: "char-kira",
  version: 1,
  world_id: "w-1",
  name: "Kira Vance",
  tagline: "Fixer",
  physical_appearance: "Trenchcoat",
  core_persona: "Sharp",
  communication_style: ["dry"],
  quirks_flaws: [],
  moral_code: ["Pragmatic"],
  baseline_psyche: {
    mood_label: "alert",
    valence: 0.1,
    arousal: 0.3,
    core_drive: "Survive",
    core_fear: "Exposure",
    default_want: "Observe",
    default_plan: "Wait",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: { happy: "https://example.com/kira-happy.png" },
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

function makeTurn(id: string, parentId: string | null, depth: number): TurnNodeRecord {
  const ws: WorldStateSnapshot = {
    turn_id: id,
    world_timestamp: `Day 1 21:0${depth}`,
    active_location_id: LOC_QUAY.id,
    scene_flags: [],
    campaign_elapsed_minutes: depth * 5,
    visited_location_ids: [LOC_QUAY.id],
    parties: [],
  };
  const cs: CharacterStateSnapshot = {
    turn_id: id,
    character_id: CHAR_KIRA.id,
    current_location_id: LOC_QUAY.id,
    mood_label: "focused",
    valence: 0.2,
    arousal: 0.4,
    active_want: "Watch",
    active_plan: "Cover the door",
    relationship_notes: {},
    equipped: [],
    inventory: [],
    care_state: {
      schema_version: 1,
      is_provisional: false,
      state_elapsed_minutes: 0,
      valence: 0.2,
      arousal: 0.4,
      dominance: 0.1,
      composure: 0.8,
      mood_variance: [0, 0, 0],
      active_emotion: "happy",
      short_mood_label: "focused",
      outward_demeanor: "Guarded",
      active_worldview: { benevolence: 0, belonging: 0, agency: 0.5 },
      appraisal: { threat: 0.1, coping: 0.8, goal_congruence: 0.6, ambiguity: 0.2 },
      relations: {},
    },
  };
  return {
    id,
    campaign_id: "camp-1",
    parent_turn_id: parentId,
    depth_index: depth,
    user_message: depth === 0 ? "" : `Prompt ${depth}`,
    actor_id: CHAR_KIRA.id,
    raw_prose: `*Kira responds at turn ${depth}.*`,
    cognition: {
      recall: "",
      feeling: "focused",
      valence: 0.2,
      arousal: 0.4,
      want: "Watch",
      plan: "Cover the door",
    },
    pre_turn: {
      user_sentiment: "tense",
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
    world_snapshot: ws,
    character_state: cs,
    character_states: { [CHAR_KIRA.id]: cs },
    recalled_items: [
      {
        id: `mem-${depth}`,
        source_type: "lore",
        title: "Shard Title",
        content: "Shard body",
        score: 0.9,
      },
    ],
    telemetry: {
      overall_status: "healthy",
      total_prompt_tokens: 900,
      total_completion_tokens: 180,
      usage_source: "exact",
      phase5_pending: false,
      total_cost_usd: 0.0085,
      paid_call_count: 3,
      phases: {},
    },
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeChapter(
  id: string,
  chapterNumber: number,
  startTurn: TurnNodeRecord,
  endTurn: TurnNodeRecord,
): CampaignChapterRecord {
  return {
    id,
    campaign_id: "camp-1",
    chapter_number: chapterNumber,
    start_turn_id: startTurn.id,
    end_turn_id: endTurn.id,
    start_turn_depth: startTurn.depth_index,
    end_turn_depth: endTurn.depth_index,
    turn_count: endTurn.depth_index - startTurn.depth_index + 1,
    title: "Chapter One",
    summary: "First stretch",
    novel_prose: "",
    prose_loaded: false,
    has_prose: true,
    pov_mode: "third_person",
    length_preset: "standard",
    steering_note: "",
    status: "ready",
    user_edited: false,
    is_latest_on_branch: true,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeSlimBundle(
  windowTurns: TurnNodeRecord[],
  treeTurns: TurnNodeRecord[],
  chapters: CampaignChapterRecord[],
): CampaignStateBundle {
  const leaf = windowTurns[windowTurns.length - 1] ?? treeTurns[treeTurns.length - 1];
  return {
    campaign: {
      id: "camp-1",
      name: "Lazy Test",
      world_id: "w-1",
      character_id: CHAR_KIRA.id,
      active_leaf_turn_id: leaf.id,
      created_at: "2026-01-01T00:00:00Z",
    },
    bundle_mode: "slim",
    active_branch_turns: windowTurns,
    all_turn_nodes: [],
    turn_tree: treeTurns.map((t) => turnRecordToTreeSummary(t, true)),
    turn_window: {
      unchaptered_total_count: windowTurns.length + 4,
      loaded_unchaptered_count: windowTurns.length,
      hidden_unchaptered_count: 4,
      oldest_loaded_turn_id: windowTurns[0]?.id ?? null,
      has_more_earlier: true,
    },
    current_world_snapshot: leaf.world_snapshot,
    current_character_state: leaf.character_state!,
    character_states: leaf.character_states,
    character_records: { [CHAR_KIRA.id]: CHAR_KIRA },
    present_character_ids: [CHAR_KIRA.id],
    active_location: LOC_QUAY,
    neighbor_locations: [],
    visible_locations: [LOC_QUAY],
    episodic_chunks: [],
    chapters,
  };
}

describe("lazy campaign turns UI & slim bundle contracts", () => {
  it("keeps all_turn_nodes empty and slims older turns beyond newest 2 in turnDelta", () => {
    const t0 = makeTurn("t0", null, 0);
    const t1 = makeTurn("t1", "t0", 1);
    const t2 = makeTurn("t2", "t1", 2);
    const prev = makeSlimBundle([t0, t1, t2], [t0, t1, t2], []);

    const t3 = makeTurn("t3", "t2", 3);
    const afterProvisional = applyProvisionalTurnSaved(prev, t3)!;
    expect(afterProvisional.bundle_mode).toBe("slim");
    expect(afterProvisional.all_turn_nodes).toEqual([]);
    expect(afterProvisional.active_branch_turns[0].is_slim).toBe(true);
    expect(afterProvisional.active_branch_turns[1].is_slim).toBe(true);
    expect(afterProvisional.active_branch_turns[2].is_slim).toBeUndefined();
    expect(afterProvisional.active_branch_turns[3].is_slim).toBeUndefined();
    expect(afterProvisional.turn_tree).toHaveLength(4);
    expect(afterProvisional.turn_window?.loaded_unchaptered_count).toBe(4);
    expect(afterProvisional.turn_window?.unchaptered_total_count).toBe(8);

    const t3Final = {
      ...t3,
      post_turn: {
        elapsed_minutes: 5,
        transition_type: "stay" as const,
        scene_flags_updated: [],
        major_event: {
          id: "me-3",
          turn_id: "t3",
          scope: "world" as const,
          date_label: "Day 1",
          title: "Dock Fired",
          summary: "Fire broke out.",
          keywords: ["dock"],
          deleted: false,
        },
      },
    };
    const delta: CampaignTurnDelta = {
      campaign: afterProvisional.campaign,
      turn: t3Final,
      current_world_snapshot: t3Final.world_snapshot,
      current_character_state: t3Final.character_state!,
      character_states: t3Final.character_states,
      character_records: afterProvisional.character_records,
      present_character_ids: [CHAR_KIRA.id],
      active_location: LOC_QUAY,
      neighbor_locations: [],
      visible_locations: [LOC_QUAY],
      episodic_chunks: [],
    };
    const afterDelta = applyPhase5TurnDelta(
      { ...afterProvisional, active_branch_major_events: [] },
      delta,
    )!;
    expect(afterDelta.all_turn_nodes).toEqual([]);
    expect(afterDelta.active_branch_major_events).toHaveLength(1);
    expect(afterDelta.active_branch_major_events![0].turn_id).toBe("t3");
  });

  it("emits closed chapter segments in slim mode and populates only loaded chapters", () => {
    const t0 = makeTurn("t0", null, 0);
    const t1 = makeTurn("t1", "t0", 1);
    const t2 = makeTurn("t2", "t1", 2);
    const t3 = makeTurn("t3", "t2", 3);
    const ch1 = makeChapter("ch-1", 1, t0, t1);

    const collapsedSegments = groupBranchTurnsByChapters([t2, t3], [ch1], {
      isSlimMode: true,
      loadedChaptersById: {},
    });
    expect(collapsedSegments.map((s) => s.kind)).toEqual(["chapter", "turn", "turn"]);
    expect(collapsedSegments[0].kind === "chapter" && collapsedSegments[0].turns).toEqual([]);

    const expandedSegments = groupBranchTurnsByChapters([t2, t3], [ch1], {
      isSlimMode: true,
      loadedChaptersById: { "ch-1": [t0, t1] },
    });
    expect(
      expandedSegments[0].kind === "chapter" &&
        expandedSegments[0].turns.map((x) => x.turn.id),
    ).toEqual(["t0", "t1"]);
  });

  it("renders slim TurnCard speaker portrait lazily, RAG count pill, ChapterCard states, and telemetry cost fallback", () => {
    const t0 = makeTurn("t0", null, 0);
    const t1 = slimTurnForFeed(makeTurn("t1", "t0", 1));
    expect(t1.character_state).toBeNull();
    expect(t1.recalled_items).toEqual([]);
    expect(t1.recalled_items_count).toBe(1);

    const cost = computeTurnTotalCostUsd(t1.telemetry);
    expect(cost).toEqual({ totalUsd: 0.0085, paidCallCount: 3 });

    const bundle = makeSlimBundle([t1], [t0, t1], []);
    const turnHtml = renderToStaticMarkup(
      <TurnCard
        turn={t1}
        turnIdx={0}
        bundle={bundle}
        character={CHAR_KIRA}
        allCampaignCharacters={[CHAR_KIRA]}
        presentCharacterIds={[CHAR_KIRA.id]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        lastTurnId="t1"
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onBranchFromTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onRetryWithRoute={() => {}}
        onDeleteLast={() => {}}
        onOpenAgentModal={() => {}}
      />,
    );
    expect(turnHtml).toContain("kira-happy.png");
    expect(turnHtml).toContain('loading="lazy"');
    expect(turnHtml).toContain('decoding="async"');
    expect(turnHtml).toContain("RAG Injected: 1 shards");

    const badgeHtml = renderToStaticMarkup(
      <TurnPreTurnBadges
        turn={{ ...t1, recalled_items_count: 3 }}
        bundle={bundle}
        character={CHAR_KIRA}
        isRoot={false}
        isNarratorTurn={false}
        isSoloTurn={false}
        memOpen={false}
        onToggleMemories={() => {}}
      />,
    );
    expect(badgeHtml).toContain("RAG Injected: 3 shards");

    const ch1 = makeChapter("ch-1", 1, t0, t0);
    const chLoadingHtml = renderToStaticMarkup(
      <ChapterCard
        chapter={ch1}
        isExpanded={true}
        isLoading={true}
        onToggleExpand={() => {}}
        onOpenInStory={() => {}}
      />,
    );
    expect(chLoadingHtml).toContain("Loading chapter turns...");

    const chErrorHtml = renderToStaticMarkup(
      <ChapterCard
        chapter={ch1}
        isExpanded={true}
        loadError="Network timeout"
        onToggleExpand={() => {}}
        onRetry={() => {}}
        onOpenInStory={() => {}}
      />,
    );
    expect(chErrorHtml).toContain("Network timeout");
    expect(chErrorHtml).toContain("Retry");

    // Story Major Events reads active_branch_major_events even when turn_0 is in a closed chapter
    const bundleWithClosedMajorEvent: CampaignStateBundle = {
      ...makeSlimBundle([t1], [t0, t1], [ch1]),
      active_branch_major_events: [
        {
          turn_id: "t0",
          depth_index: 0,
          major_event: {
            id: "me-closed",
            turn_id: "t0",
            scope: "world",
            date_label: "Day 1",
            title: "Vault Unsealed",
            summary: "Closed chapter event",
            keywords: ["vault"],
            deleted: false,
          },
        },
      ],
    };
    const events = buildStoryMajorEvents(bundleWithClosedMajorEvent);
    expect(events.some((e) => e.title === "Vault Unsealed" && e.turnId === "t0")).toBe(true);
  });

  it("omits TurnCard DOM inside collapsed chapters and shows Load earlier turns bar in slim ChatStage", () => {
    const t0 = makeTurn("t0", null, 0);
    const t1 = makeTurn("t1", "t0", 1);
    const t2 = slimTurnForFeed(makeTurn("t2", "t1", 2));
    const ch1 = makeChapter("ch-1", 1, t0, t1);
    const bundle = makeSlimBundle([t2], [t0, t1, t2], [ch1]);

    const html = renderToStaticMarkup(
      <ChatStage
        bundle={bundle}
        character={CHAR_KIRA}
        isStreaming={false}
        liveStream={null}
        onSendTurn={() => {}}
        onCheckoutTurn={() => {}}
      />,
    );
    expect(html).toContain("Chapter One");
    expect(html).toContain("Load earlier turns (4 hidden)");
    expect(html).not.toContain('data-turn-id="t0"');
    expect(html).toContain('data-turn-id="t2"');
  });
});
