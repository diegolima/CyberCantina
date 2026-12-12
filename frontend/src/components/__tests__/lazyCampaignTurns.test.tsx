import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  CampaignTurnDelta,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  TurnInspectionDetailResponse,
  TurnNodeRecord,
  WorldRecord,
  WorldStateSnapshot,
} from "../../types";
import { ChapterCard } from "../chat/ChapterCard";
import { ChatStage } from "../ChatStage";
import { ContextHealthModal } from "../chat/ContextHealthModal";
import { computeTurnTotalCostUsd } from "../chat/proseTelemetryHelpers";
import { TurnCard } from "../chat/TurnCard";
import { TurnPreTurnBadges } from "../chat/turnCard/TurnPreTurnBadges";
import { buildSwipePreviewText } from "../chat/TurnSwipeSwitcher";
import { AgentChangesModal } from "../inspector/AgentChangesModal";
import { LiveInspector } from "../LiveInspector";
import { groupBranchTurnsByChapters } from "../story/chapterHelpers";
import { StoryChaptersTab } from "../story/StoryChaptersTab";
import { buildStoryMajorEvents } from "../story/storyMajorEvents";
import { computeContinuousStayInfo } from "../../utils/midCampaignCharacter";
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

  it("replaces swiped first unchaptered turn after a closed chapter without duplicating", () => {
    const t5 = makeTurn("t5", "t4", 5);
    const t6 = makeTurn("t6", "t5", 6);
    const ch1 = makeChapter("ch-1", 1, makeTurn("t0", null, 0), t5);
    const prev = makeSlimBundle([t6], [t5, t6], [ch1]);

    const t6Swipe: TurnNodeRecord = {
      ...makeTurn("t6b", "t5", 6),
      user_message: "Prompt 6",
    };
    const next = applyProvisionalTurnSaved(prev, t6Swipe)!;
    expect(next.active_branch_turns.map((t) => t.id)).toEqual(["t6b"]);
  });

  it("disables StoryChaptersTab Edit button until chapter prose loads and enables when prose_loaded", () => {
    const t0 = makeTurn("t0", null, 0);
    const t1 = makeTurn("t1", "t0", 1);
    const slimCh = makeChapter("ch-1", 1, t0, t1);
    const slimBundle = makeSlimBundle([t1], [t0, t1], [slimCh]);

    const pendingHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={slimBundle}
        selectedChapterId="ch-1"
        onSelectChapterId={() => {}}
      />,
    );
    expect(pendingHtml).toMatch(/<button[^>]*disabled=""[^>]*>.*?Edit<\/span><\/button>/s);

    const loadedCh: CampaignChapterRecord = {
      ...slimCh,
      prose_loaded: true,
      novel_prose: "Loaded prose body.",
    };
    const loadedHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={{ ...slimBundle, chapters: [loadedCh] }}
        selectedChapterId="ch-1"
        onSelectChapterId={() => {}}
      />,
    );
    const editBtnMatch = loadedHtml.match(/<button[^>]*>[^<]*<svg[^>]*>.*?Edit<\/span><\/button>/s);
    expect(editBtnMatch?.[0]).toBeDefined();
    expect(editBtnMatch![0]).not.toContain("disabled=");
  });

  it("renders AgentChangesModal parent_world_snapshot and parent_character_states from turnDetail when parent is absent", () => {
    const t4 = makeTurn("t4", "t3", 4);
    const t4ParentWorld: WorldStateSnapshot = {
      ...t4.world_snapshot,
      turn_id: "t3",
      world_timestamp: "Day 1 19:45",
      active_location_id: LOC_QUAY.id,
    };
    const t4ParentCharState: CharacterStateSnapshot = {
      ...t4.character_state!,
      turn_id: "t3",
      mood_label: "wary-parent-mood",
    };
    const locHarbor: LocationNode = {
      ...LOC_QUAY,
      id: "loc-harbor",
      name: "Harbor Vault",
      is_starting_location: false,
    };
    const t4Inspected: TurnNodeRecord = {
      ...t4,
      world_snapshot: {
        ...t4.world_snapshot,
        world_timestamp: "Day 1 20:10",
        active_location_id: locHarbor.id,
      },
      post_turn: {
        elapsed_minutes: 25,
        transition_type: "move_existing",
        target_location_id: locHarbor.id,
        new_world_timestamp: "Day 1 20:10",
        scene_flags_updated: [],
        character_deltas: {
          [CHAR_KIRA.id]: {
            mood_label: "relieved-now",
            valence_delta: 0.2,
            arousal_delta: 0,
            affect_tone: "warm",
            stance_updates: {},
            items_equipped: [],
            items_unequipped: [],
            items_obtained: [],
            items_removed: [],
            location_transition: "stay_here",
            new_memories: [],
          },
        },
      },
    };
    const turnDetail: TurnInspectionDetailResponse = {
      turn: t4Inspected,
      parent_world_snapshot: t4ParentWorld,
      parent_character_states: { [CHAR_KIRA.id]: t4ParentCharState },
      parent_character_state: t4ParentCharState,
    };
    const bundleWithMissingParent: CampaignStateBundle = {
      ...makeSlimBundle([t4], [t4], []),
      visible_locations: [LOC_QUAY, locHarbor],
      active_location: locHarbor,
    };

    const clerkHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: "t4", agentKey: "clerk" }}
        bundle={bundleWithMissingParent}
        turnDetail={turnDetail}
        onClose={() => {}}
      />,
    );
    expect(clerkHtml).toContain("Day 1 19:45");
    expect(clerkHtml).toContain("Sluice Quay");
    expect(clerkHtml).toContain("Harbor Vault");

    const charHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: "t4", agentKey: CHAR_KIRA.id }}
        bundle={bundleWithMissingParent}
        turnDetail={turnDetail}
        onClose={() => {}}
      />,
    );
    expect(charHtml).toContain("(was: wary-parent-mood)");
    expect(charHtml).toContain("relieved-now");
  });

  it("uses previous_turn_character_states in LiveInspector when active_branch_turns has 1 turn", () => {
    const tLeaf = makeTurn("t10", "t9", 10);
    const prevState: CharacterStateSnapshot = {
      ...tLeaf.character_state!,
      turn_id: "t9",
      mood_label: "somber",
      valence: -0.4,
    };
    const slimSingleTurnBundle: CampaignStateBundle = {
      ...makeSlimBundle([tLeaf], [tLeaf], []),
      previous_turn_character_states: { [CHAR_KIRA.id]: prevState },
    };
    const world: WorldRecord = {
      id: "w-1",
      name: "Kowloon Harbor",
      global_rules: {
        genre: "noir",
        tone: "dark",
        setting_overview: "Rain-slick dockside.",
        tech_or_magic_rules: "Grounded cyberpunk.",
        starting_timestamp: "Day 1 08:00",
      },
      created_at: "2026-01-01T00:00:00Z",
      locations: [LOC_QUAY],
      edges: [],
      lore_nodes: [],
    };
    const html = renderToStaticMarkup(
      <LiveInspector
        bundle={slimSingleTurnBundle}
        world={world}
        character={CHAR_KIRA}
      />,
    );
    expect(html).toContain("Mood shifted this turn");
  });

  it("handles swipe_group_key truncation, empty first prompt, TurnTreeNodeSummary stay info, and ContextHealthModal turnsCount", () => {
    const sharedPrefix = "A".repeat(220);
    const s1 = {
      ...turnRecordToTreeSummary({ ...makeTurn("s1", "t0", 1), user_message: `${sharedPrefix} ONE` }, true),
      swipe_group_key: `${sharedPrefix}_hash_one`,
    };
    const s2 = {
      ...turnRecordToTreeSummary({ ...makeTurn("s2", "t0", 1), user_message: `${sharedPrefix} TWO` }, true),
      swipe_group_key: `${sharedPrefix}_hash_two`,
    };
    const editedRes = buildSwipePreviewText(s2, s1);
    expect(editedRes.isEditedPrompt).toBe(true);

    const emptyFirst = {
      ...turnRecordToTreeSummary({ ...makeTurn("e1", "t0", 1), user_message: "   " }, true),
      swipe_group_key: "hash_empty",
    };
    const emptyPromptRes = buildSwipePreviewText(s2, emptyFirst);
    expect(emptyPromptRes.isEditedPrompt).toBe(false);

    const stayNodes = [0, 1, 2].map((d) =>
      turnRecordToTreeSummary(
        {
          ...makeTurn(`stay_${d}`, d === 0 ? null : `stay_${d - 1}`, d),
          actor_id: d === 0 ? "__arrival__" : CHAR_KIRA.id,
        },
        true,
      ),
    );
    expect(computeContinuousStayInfo(stayNodes, LOC_QUAY.id)).toEqual({
      startTurnId: "stay_1",
      startDepth: 1,
      turnCount: 2,
    });

    const tenTurns = Array.from({ length: 10 }, (_, idx) =>
      makeTurn(`h${idx}`, idx === 0 ? null : `h${idx - 1}`, idx),
    );
    const slimHealthBundle = makeSlimBundle(tenTurns.slice(-2), tenTurns, []);
    const modalHtml = renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={() => {}}
        telemetry={tenTurns[9].telemetry ?? null}
        turnDepth={9}
        bundle={slimHealthBundle}
        characters={[CHAR_KIRA]}
        initialTab="scene_recall"
      />,
    );
    expect(modalHtml).toContain("10 branch turns");
  });
});
