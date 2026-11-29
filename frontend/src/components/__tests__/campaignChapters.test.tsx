import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  TurnNodeRecord,
  WorldStateSnapshot,
} from "../../types";
import { ChapterCard } from "../chat/ChapterCard";
import { TurnCard } from "../chat/TurnCard";
import { ChapterCreateModal } from "../story/ChapterCreateModal";
import { StoryModal } from "../story/StoryModal";
import {
  findChapterForTurnId,
  formatCampaignStoryMarkdown,
  getEligibleBoundaryEndTurns,
  getEligibleNewChapterEndTurns,
  getEligibleSplitAfterTurns,
  getNextChapterStartTurn,
  getOpenChapterTurnSpan,
  groupBranchTurnsByChapters,
  isTurnProtectedByChapterBoundary,
} from "../story/chapterHelpers";

const LOC_SLUICE: LocationNode = {
  id: "loc-sluice",
  world_id: "w-1",
  name: "The Sluice",
  summary: "Canal checkpoint.",
  description: "Iron shutters above dark water.",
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
  tagline: "Ex-corp fixer",
  physical_appearance: "Chrome-trimmed trenchcoat",
  core_persona: "Fixer",
  communication_style: ["dry"],
  quirks_flaws: [],
  moral_code: ["Pragmatic"],
  baseline_psyche: {
    mood_label: "alert",
    valence: 0.1,
    arousal: 0.3,
    core_drive: "Close the deal",
    core_fear: "Betrayal",
    default_want: "Read the room",
    default_plan: "Watch the door",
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
  created_at: "2026-01-01T00:00:00Z",
};

function makeTurn(id: string, parentId: string | null, depth: number): TurnNodeRecord {
  const ws: WorldStateSnapshot = {
    turn_id: id,
    world_timestamp: `Day 1 21:0${depth}`,
    active_location_id: LOC_SLUICE.id,
    scene_flags: [],
    campaign_elapsed_minutes: depth * 5,
    visited_location_ids: [LOC_SLUICE.id],
    parties: [],
  };
  const cs: CharacterStateSnapshot = {
    turn_id: id,
    character_id: CHAR_KIRA.id,
    current_location_id: LOC_SLUICE.id,
    mood_label: "alert",
    valence: 0.1,
    arousal: 0.3,
    active_want: "watch",
    active_plan: "listen",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  return {
    id,
    campaign_id: "camp-1",
    parent_turn_id: parentId,
    depth_index: depth,
    user_message: depth === 0 ? "" : `Turn ${depth} user action`,
    actor_id: CHAR_KIRA.id,
    raw_prose: `*Kira responds on turn ${depth}.*`,
    cognition: {
      recall: "",
      feeling: "alert",
      valence: 0.1,
      arousal: 0.3,
      want: "watch",
      plan: "listen",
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
    recalled_items: [],
    created_at: `2026-01-01T00:0${depth}:00Z`,
  };
}

const TURNS: TurnNodeRecord[] = [
  makeTurn("t0", null, 0),
  makeTurn("t1", "t0", 1),
  makeTurn("t2", "t1", 2),
  makeTurn("t3", "t2", 3),
];

const CHAPTER_1: CampaignChapterRecord = {
  id: "chap-1",
  campaign_id: "camp-1",
  start_turn_id: "t0",
  end_turn_id: "t2",
  title: "Rain at the Sluice",
  summary: "Deckard and Kira secure passage past the canal lock.",
  novel_prose: "Rain hammered the iron shutters as Kira checked the lock.",
  status: "ready",
  error_message: null,
  user_edited: false,
  pov_mode: "third_person",
  length_preset: "standard",
  steering_note: "",
  prose_model_name: "qwen3:14b",
  created_at: "2026-01-01T00:05:00Z",
  updated_at: "2026-01-01T00:05:00Z",
  chapter_number: 1,
  start_turn_depth: 0,
  end_turn_depth: 2,
  turn_count: 3,
  is_latest_on_branch: true,
};

function makeBundle(chapters: CampaignChapterRecord[] = [CHAPTER_1]): CampaignStateBundle {
  return {
    campaign: {
      id: "camp-1",
      name: "Sluice Run",
      world_id: "w-1",
      character_id: CHAR_KIRA.id,
      active_leaf_turn_id: "t3",
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: TURNS,
    all_turn_nodes: TURNS,
    current_world_snapshot: TURNS[3].world_snapshot,
    current_character_state: TURNS[3].character_state,
    character_states: { [CHAR_KIRA.id]: TURNS[3].character_state },
    character_records: { [CHAR_KIRA.id]: CHAR_KIRA },
    present_character_ids: [CHAR_KIRA.id],
    active_location: LOC_SLUICE,
    neighbor_locations: [],
    visible_locations: [LOC_SLUICE],
    visible_edges: [],
    containers: [],
    world_lore_nodes: [],
    episodic_chunks: [],
    all_episodic_chunks: [],
    chapters,
  };
}

describe("Campaign Chapters helpers & SSR components", () => {
  it("partitions turns into chapter segments and open turns cleanly", () => {
    const segs = groupBranchTurnsByChapters(TURNS, [CHAPTER_1]);
    expect(segs).toHaveLength(2);
    expect(segs[0].kind).toBe("chapter");
    if (segs[0].kind === "chapter") {
      expect(segs[0].turns.map((x) => x.turn.id)).toEqual(["t0", "t1", "t2"]);
      expect(segs[0].turns.map((x) => x.turnIdx)).toEqual([0, 1, 2]);
    }
    expect(segs[1].kind).toBe("turn");
    if (segs[1].kind === "turn") {
      expect(segs[1].turn.id).toBe("t3");
      expect(segs[1].turnIdx).toBe(3);
    }

    expect(findChapterForTurnId(TURNS, [CHAPTER_1], "t1")?.id).toBe("chap-1");
    expect(findChapterForTurnId(TURNS, [CHAPTER_1], "t3")).toBeNull();
    expect(getNextChapterStartTurn(TURNS, [])?.id).toBe("t0");
    expect(getNextChapterStartTurn(TURNS, [CHAPTER_1])?.id).toBe("t3");
    expect(getEligibleNewChapterEndTurns(TURNS, [CHAPTER_1]).map((t) => t.id)).toEqual(["t3"]);
    expect(isTurnProtectedByChapterBoundary("t2", [CHAPTER_1])).toBe(true);
    expect(isTurnProtectedByChapterBoundary("t3", [CHAPTER_1])).toBe(false);
    expect(getEligibleSplitAfterTurns(TURNS, CHAPTER_1).map((t) => t.id)).toEqual(["t1"]);
    expect(getEligibleBoundaryEndTurns(TURNS, [CHAPTER_1], CHAPTER_1).map((t) => t.id)).toEqual([
      "t1",
      "t2",
      "t3",
    ]);
  });

  it("formats active-branch chapters into Story Markdown", () => {
    const md = formatCampaignStoryMarkdown("Sluice Run", [CHAPTER_1]);
    expect(md).toContain("# Sluice Run");
    expect(md).toContain("## Chapter 1: Rain at the Sluice");
    expect(md).toContain("*Deckard and Kira secure passage past the canal lock.*");
    expect(md).toContain("Rain hammered the iron shutters");
  });

  it("renders ChapterCard collapsed by default and inline turns when expanded", () => {
    const collapsedHtml = renderToStaticMarkup(
      <ChapterCard
        chapter={CHAPTER_1}
        isExpanded={false}
        onToggleExpand={vi.fn()}
        onOpenInStory={vi.fn()}
      >
        <div>INNER_TURN</div>
      </ChapterCard>
    );
    expect(collapsedHtml).toContain("Chapter 1");
    expect(collapsedHtml).toContain("Rain at the Sluice");
    expect(collapsedHtml).toContain("Deckard and Kira secure passage");
    expect(collapsedHtml).toContain("Expand");
    expect(collapsedHtml).toContain("Open Chapter");
    expect(collapsedHtml).not.toContain("INNER_TURN");

    const expandedHtml = renderToStaticMarkup(
      <ChapterCard
        chapter={CHAPTER_1}
        isExpanded={true}
        onToggleExpand={vi.fn()}
        onOpenInStory={vi.fn()}
      >
        <div>INNER_TURN</div>
      </ChapterCard>
    );
    expect(expandedHtml).toContain("Collapse");
    expect(expandedHtml).toContain("INNER_TURN");
  });

  it("renders TurnCard Close Chapter button only outside closed chapters and locks Delete on chapter boundary", () => {
    const bundle = makeBundle([CHAPTER_1]);
    const openTurnHtml = renderToStaticMarkup(
      <TurnCard
        turn={TURNS[3]}
        turnIdx={3}
        bundle={bundle}
        character={CHAR_KIRA}
        allCampaignCharacters={[CHAR_KIRA]}
        presentCharacterIds={[CHAR_KIRA.id]}
        siblings={[TURNS[3]]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        onToggleCognition={vi.fn()}
        onToggleMemories={vi.fn()}
        onCheckoutTurn={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSwipeRegenerate={vi.fn()}
        onDeleteLast={vi.fn()}
        onOpenAgentModal={vi.fn()}
        isInsideClosedChapter={false}
        isChapterBoundaryLocked={true}
        onRequestCloseChapter={vi.fn()}
      />
    );
    expect(openTurnHtml).toContain('data-turn-close-chapter="t3"');
    expect(openTurnHtml).toContain("Cannot delete a turn that closes a chapter");

    const insideTurnHtml = renderToStaticMarkup(
      <TurnCard
        turn={TURNS[1]}
        turnIdx={1}
        bundle={bundle}
        character={CHAR_KIRA}
        allCampaignCharacters={[CHAR_KIRA]}
        presentCharacterIds={[CHAR_KIRA.id]}
        siblings={[TURNS[1]]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        onToggleCognition={vi.fn()}
        onToggleMemories={vi.fn()}
        onCheckoutTurn={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSwipeRegenerate={vi.fn()}
        onDeleteLast={vi.fn()}
        onOpenAgentModal={vi.fn()}
        isInsideClosedChapter={true}
        onRequestCloseChapter={vi.fn()}
      />
    );
    expect(insideTurnHtml).not.toContain("data-turn-close-chapter");
  });

  it("renders ChapterCreateModal and StoryModal Chapters tab", () => {
    const createHtml = renderToStaticMarkup(
      <ChapterCreateModal
        isOpen={true}
        campaignId="camp-1"
        turns={TURNS}
        chapters={[CHAPTER_1]}
        initialEndTurnId="t3"
        onClose={vi.fn()}
        onCreateAndStream={vi.fn()}
        onCreatedManual={vi.fn()}
      />
    );
    expect(createHtml).toContain("Close Chapter 2");
    expect(createHtml).toContain("Contiguous Span: Turns #3–#3");
    expect(createHtml).toContain("Generate with Prose LLM");
    expect(createHtml).toContain("Create Manual / Fold Only");

    const storyHtml = renderToStaticMarkup(
      <StoryModal
        isOpen={true}
        initialTab="chapters"
        onClose={vi.fn()}
        bundle={makeBundle([CHAPTER_1])}
        onZoomToTurn={vi.fn()}
        onSwitchTimeline={vi.fn()}
        onBranchFromTurn={vi.fn()}
        onOpenNewChapterModal={vi.fn()}
        onOpenEpisodicMemory={vi.fn()}
      />
    );
    expect(storyHtml).toContain("Chapters");
    expect(storyHtml).toContain("Rain at the Sluice");
    expect(storyHtml).toContain("Export Story (.md)");
    expect(storyHtml).toContain("Rain hammered the iron shutters");
    expect(storyHtml).toContain("AI episodic memory");
    expect(storyHtml).toContain("Open Turns");
    expect(storyHtml).toContain("#3–#3");
    expect(storyHtml).toContain("1 unchaptered turn");

    // Open-turn span helper covers empty, Turn #0-only, trailing open, and fully closed states
    expect(getOpenChapterTurnSpan([TURNS[0]], [])).toBeNull();
    expect(getOpenChapterTurnSpan(TURNS, [])).toEqual({
      startTurnDepth: 0,
      endTurnDepth: 3,
      turnCount: 4,
    });
    expect(getOpenChapterTurnSpan(TURNS, [CHAPTER_1])).toEqual({
      startTurnDepth: 3,
      endTurnDepth: 3,
      turnCount: 1,
    });
    expect(
      getOpenChapterTurnSpan(TURNS.slice(0, 3), [CHAPTER_1])
    ).toBeNull();

    // Empty Chapters state surfaces open turn span + 1-click Inspect AI Episodic Memory CTA
    const emptyChaptersHtml = renderToStaticMarkup(
      <StoryModal
        isOpen={true}
        onClose={vi.fn()}
        bundle={makeBundle([])}
        onZoomToTurn={vi.fn()}
        onSwitchTimeline={vi.fn()}
        onBranchFromTurn={vi.fn()}
        onOpenNewChapterModal={vi.fn()}
        onOpenEpisodicMemory={vi.fn()}
      />
    );
    expect(emptyChaptersHtml).toContain("Turns #0–#3");
    expect(emptyChaptersHtml).toContain("4 open turns");
    expect(emptyChaptersHtml).toContain("New Chapter");
    expect(emptyChaptersHtml).toContain("Inspect AI Episodic Memory");
  });
});
