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
import { MarkdownEditor } from "../shared/MarkdownEditor";
import { ChapterCreateModal } from "../story/ChapterCreateModal";
import { ChapterMarkdown } from "../story/ChapterMarkdown";
import { StoryChaptersTab } from "../story/StoryChaptersTab";
import { StoryModal } from "../story/StoryModal";
import {
  createChapterStreamRunner,
  schedulePendingChapterStream,
} from "../story/useChapterGenerationStream";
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
  resolveChapterRegenMetadata,
  resolveNextSplitAfterTurnId,
  shouldResetChapterUiState,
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
    current_character_state: TURNS[3].character_state!,
    character_states: { [CHAR_KIRA.id]: TURNS[3].character_state! },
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
    expect(emptyChaptersHtml).not.toContain("story-chapters-mobile-bar");
  });

  it("renders immediate streaming banner, Stop button, and placeholder when opened with pendingChapterStream", () => {
    const generatingChapter: CampaignChapterRecord = {
      ...CHAPTER_1,
      id: "chap-gen",
      title: "",
      summary: "",
      novel_prose: "",
      status: "generating",
      prose_model_name: null,
    };
    const html = renderToStaticMarkup(
      <StoryModal
        isOpen={true}
        initialTab="chapters"
        initialChapterId={generatingChapter.id}
        pendingChapterStream={{
          chapterId: generatingChapter.id,
          povMode: "third_person",
          lengthPreset: "standard",
          steeringNote: "",
          keepExistingTitle: false,
          overwriteUserEdits: true,
        }}
        onClose={vi.fn()}
        bundle={makeBundle([generatingChapter])}
        onZoomToTurn={vi.fn()}
        onSwitchTimeline={vi.fn()}
        onBranchFromTurn={vi.fn()}
      />
    );
    expect(html).toContain("Preparing chapter transcript...");
    expect(html).toContain("Writing…");
    expect(html).toContain("Streaming chapter prose…");
    expect(html).toContain("Stop");
    expect(html).not.toContain("No novel prose written yet");
  });

  it("ignores stale AbortError from superseded stream and delivers active stream events", async () => {
    const events: string[] = [];
    const phases: string[] = [];
    const tokens: string[] = [];
    const metadataCalls: Array<{ title: string; summary: string }> = [];
    const doneIds: string[] = [];
    const errors: string[] = [];
    const refreshedBundles: CampaignStateBundle[] = [];
    let finishedCount = 0;

    const firstStreamControl: { rejectAbort: (() => void) | null } = {
      rejectAbort: null,
    };
    let callIdx = 0;
    const bundleAfter = makeBundle([CHAPTER_1]);

    const runner = createChapterStreamRunner({
      streamCampaignChapterGeneration: async (
        _campaignId,
        chapterId,
        _payload,
        callbacks,
        signal
      ) => {
        callIdx += 1;
        const idx = callIdx;
        if (idx === 1) {
          await new Promise<void>((_resolve, reject) => {
            firstStreamControl.rejectAbort = () => {
              const abortErr = new Error("Aborted");
              abortErr.name = "AbortError";
              reject(abortErr);
            };
          });
          return;
        }
        expect(signal?.aborted).toBe(false);
        callbacks.onPhase?.({ detail: "Writing novel chapter..." });
        callbacks.onToken?.("Rain fell ");
        callbacks.onToken?.("across the lock.");
        callbacks.onMetadata?.({
          title: "Rain at the Sluice",
          summary: "Kira holds the lock.",
        });
        callbacks.onDone?.({ chapter_id: chapterId, bundle: bundleAfter });
      },
      getCampaignState: async () => bundleAfter,
      isMounted: () => true,
      onStart: (id) => events.push(`start:${id}`),
      onPhase: (p) => {
        if (p.detail) phases.push(p.detail);
      },
      onRouting: () => {},
      onToken: (delta) => tokens.push(delta),
      onMetadata: (meta) => metadataCalls.push(meta),
      onDone: (data) => doneIds.push(data.chapter_id),
      onError: (detail) => errors.push(detail),
      onBundleRefresh: (b) => refreshedBundles.push(b),
      onStreamFinished: () => {
        finishedCount += 1;
      },
    });

    const req = {
      chapterId: "chap-1",
      povMode: "third_person" as const,
      lengthPreset: "standard" as const,
      steeringNote: "",
      keepExistingTitle: false,
      overwriteUserEdits: true,
    };

    const firstPromise = runner.start("camp-1", req);
    const secondPromise = runner.start("camp-1", req);
    // Reject the superseded stream AFTER stream 2 is active
    firstStreamControl.rejectAbort?.();
    await Promise.all([firstPromise, secondPromise]);

    expect(events).toEqual(["start:chap-1", "start:chap-1"]);
    expect(refreshedBundles).toEqual([]);
    expect(errors).toEqual([]);
    expect(phases).toEqual(["Writing novel chapter..."]);
    expect(tokens.join("")).toBe("Rain fell across the lock.");
    expect(metadataCalls).toEqual([
      { title: "Rain at the Sluice", summary: "Kira holds the lock." },
    ]);
    expect(doneIds).toEqual(["chap-1"]);
    expect(finishedCount).toBe(1);
  });

  it("refreshes bundle on user-initiated stop and cleans up on unexpected EOF", async () => {
    const refreshedBundles: CampaignStateBundle[] = [];
    const errors: string[] = [];
    let finishedCount = 0;
    const bundleFresh = makeBundle([CHAPTER_1]);

    let mode: "abort" | "eof" = "abort";
    const runner = createChapterStreamRunner({
      streamCampaignChapterGeneration: async (
        _campaignId,
        _chapterId,
        _payload,
        _callbacks,
        signal
      ) => {
        if (mode === "eof") return;
        await new Promise<void>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            const abortErr = new Error("User aborted");
            abortErr.name = "AbortError";
            reject(abortErr);
          });
        });
      },
      getCampaignState: async () => bundleFresh,
      isMounted: () => true,
      onStart: () => {},
      onPhase: () => {},
      onRouting: () => {},
      onToken: () => {},
      onMetadata: () => {},
      onDone: () => {},
      onError: (detail) => errors.push(detail),
      onBundleRefresh: (b) => refreshedBundles.push(b),
      onStreamFinished: () => {
        finishedCount += 1;
      },
    });

    const req = {
      chapterId: "chap-1",
      povMode: "third_person" as const,
      lengthPreset: "standard" as const,
      steeringNote: "",
      keepExistingTitle: false,
      overwriteUserEdits: true,
    };

    const stopPromise = runner.start("camp-1", req);
    runner.stop();
    await stopPromise;
    expect(refreshedBundles).toHaveLength(1);
    expect(errors).toEqual([]);
    expect(finishedCount).toBe(1);

    mode = "eof";
    await runner.start("camp-1", req);
    expect(finishedCount).toBe(2);
  });

  it("cancels scheduled pending stream when cleaned up before macrotask fires (StrictMode cycle)", async () => {
    const fired: string[] = [];
    const req = {
      chapterId: "chap-1",
      povMode: "third_person" as const,
      lengthPreset: "standard" as const,
      steeringNote: "",
      keepExistingTitle: false,
      overwriteUserEdits: true,
    };

    const cancelFirst = schedulePendingChapterStream(req, (r) =>
      fired.push(`first:${r.chapterId}`)
    );
    cancelFirst();
    const cancelSecond = schedulePendingChapterStream(req, (r) =>
      fired.push(`second:${r.chapterId}`)
    );

    await new Promise<void>((resolve) => {
      globalThis.setTimeout(resolve, 15);
    });
    cancelSecond();

    expect(fired).toEqual(["second:chap-1"]);
  });

  it("renders ChapterMarkdown with book formatting, GFM parity, and hardened XSS/image blocking", () => {
    const prose = [
      "### The Canal Lock",
      "",
      "> *Keep your head down.*",
      "",
      "Rain **hammered** the shutters while <i>Kira</i> checked the seal.",
      "",
      "* * *",
      "",
      "- [x] Lock secured",
      "",
      "| Gate | Status |",
      "| --- | --- |",
      "| North | Open |",
      "",
      "See [manifest](https://evil.example/track), [xss](javascript:alert(1)), ![map](https://evil.example/pixel.png), and ![](https://evil.example/blank.png).",
      "",
      "Age < 30 outside <world> tag.",
      "",
      "<script>alert(1)</script>",
    ].join("\n");

    const html = renderToStaticMarkup(
      <ChapterMarkdown content={prose} variant="reader" />
    );
    expect(html).toContain("chapter-markdown chapter-markdown--reader");
    expect(html).toContain("<h3>The Canal Lock</h3>");
    expect(html).toContain("<blockquote>");
    expect(html).toContain("<strong>hammered</strong>");
    expect(html).toContain("<em>Kira</em>");
    expect(html).toContain('<hr class="chapter-md-scene-break"');
    expect(html).toContain('class="chapter-md-table-wrap"');
    expect(html).toContain("<td>Open</td>");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("disabled");
    expect(html).toContain("[Image: map]");
    expect(html).toContain("[Image]");
    expect(html).toContain("Age &lt; 30");
    expect(html).not.toContain("<a ");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<script>");

    const previewHtml = renderToStaticMarkup(
      <ChapterMarkdown content="Preview paragraph." variant="preview" />
    );
    expect(previewHtml).toContain("chapter-markdown chapter-markdown--preview");
  });

  it("renders MarkdownEditor toolbar, view modes, word stats, and status indicators", () => {
    const splitHtml = renderToStaticMarkup(
      <MarkdownEditor
        value={"### Scene\n\nRain **fell** over the dock."}
        onChange={vi.fn()}
        renderPreview={(md) => <ChapterMarkdown content={md} variant="preview" />}
        initialMode="split"
        isDirty={true}
      />
    );
    expect(splitHtml).toContain("aria-label=\"Bold\"");
    expect(splitHtml).toContain("aria-label=\"Italic\"");
    expect(splitHtml).toContain("aria-label=\"Scene Heading\"");
    expect(splitHtml).toContain("aria-label=\"Insert Scene Break\"");
    expect(splitHtml).toContain("md-editor-body--split");
    expect(splitHtml).toContain("<strong>fell</strong>");
    expect(splitHtml).toContain("6 words · 1 min read");
    expect(splitHtml).toContain("Unsaved changes");

    const savedHtml = renderToStaticMarkup(
      <MarkdownEditor
        value="Steady prose."
        onChange={vi.fn()}
        renderPreview={(md) => <ChapterMarkdown content={md} variant="preview" />}
        initialMode="write"
        isDirty={false}
        savedJustNow={true}
      />
    );
    expect(savedHtml).toContain("md-editor-status--saved");
    expect(savedHtml).toContain(">Saved<");
  });

  it("renders StoryChaptersTab reader word stats, full-width edit workspace, and inline unsaved-changes banner", () => {
    const bundle = makeBundle([CHAPTER_1]);

    const readerHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={bundle}
        selectedChapterId={CHAPTER_1.id}
        onSelectChapterId={vi.fn()}
        onOpenNewChapterModal={vi.fn()}
      />
    );
    expect(readerHtml).toContain("10 words · 1 min read");
    expect(readerHtml).toContain("chapter-markdown--reader");

    const editHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={bundle}
        selectedChapterId={CHAPTER_1.id}
        onSelectChapterId={vi.fn()}
        onOpenNewChapterModal={vi.fn()}
        initialIsEditing={true}
      />
    );
    expect(editHtml).toContain("story-chapters-layout--editing");
    expect(editHtml).toContain("story-chapters-reader--editing");
    expect(editHtml).not.toContain('aria-label="Chapter list"');
    expect(editHtml).not.toContain("story-chapters-mobile-bar");
    expect(editHtml).toContain("Title &amp; Card Summary");
    // Non-empty chapter title collapses metadata strip by default and disables clean Save buttons
    expect(editHtml).toContain('class="story-chapter-meta-toggle" aria-expanded="false"');
    expect(editHtml).not.toContain('id="story-chapter-edit-title"');
    expect(editHtml).toContain("md-editor-toolbar");
    expect(editHtml).toMatch(/disabled=""[^>]*title="No unsaved changes"[^>]*>.*Save<\/span>/);
    expect(editHtml).toMatch(/disabled=""[^>]*title="No unsaved changes"[^>]*>.*Save &amp; Close<\/span>/);
    expect(editHtml).toMatch(/disabled=""[^>]*title="Finish or cancel chapter editing first"[^>]*>.*Export Story \(\.md\)/);
    expect(editHtml).toMatch(/disabled=""[^>]*title="Finish or cancel chapter editing first"[^>]*>.*New Chapter/);
    expect(editHtml).toMatch(/disabled=""[^>]*title="Finish or cancel chapter editing first"[^>]*>.*Boundaries/);

    // Empty chapter title auto-expands Title & Card Summary strip on edit entry
    const untitledChapter: CampaignChapterRecord = { ...CHAPTER_1, title: "" };
    const untitledEditHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={makeBundle([untitledChapter])}
        selectedChapterId={untitledChapter.id}
        onSelectChapterId={vi.fn()}
        initialIsEditing={true}
      />
    );
    expect(untitledEditHtml).toContain('class="story-chapter-meta-toggle" aria-expanded="true"');
    expect(untitledEditHtml).toContain('id="story-chapter-edit-title"');

    const unsavedHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={bundle}
        selectedChapterId={CHAPTER_1.id}
        onSelectChapterId={vi.fn()}
        initialIsEditing={true}
        initialShowUnsavedBanner={true}
      />
    );
    expect(unsavedHtml).toContain("You have unsaved changes to this chapter.");
    expect(unsavedHtml).toContain("Keep Editing");
    expect(unsavedHtml).toContain("Discard Changes");
    expect(unsavedHtml).toContain("Save &amp; Leave");
  });

  it("resolveNextSplitAfterTurnId preserves valid split selection on in-place updates and resets on chapter switch", () => {
    const ch1Turns = [
      makeTurn("t-0", null, 0),
      makeTurn("t-1", "t-0", 1),
      makeTurn("t-2", "t-1", 2),
      makeTurn("t-3", "t-2", 3),
    ];
    const ch1WithUpdatedEnd: CampaignChapterRecord = {
      ...CHAPTER_1,
      start_turn_id: "t-0",
      end_turn_id: "t-3",
    };
    const eligible = getEligibleSplitAfterTurns(ch1Turns, {
      start_turn_id: ch1WithUpdatedEnd.start_turn_id,
      end_turn_id: ch1WithUpdatedEnd.end_turn_id,
    });
    expect(eligible.map((t) => t.id)).toEqual(["t-1", "t-2"]);

    // In-place branch/boundary update within the same chapter keeps valid user selection
    expect(resolveNextSplitAfterTurnId(eligible, "t-2", false)).toBe("t-2");
    // Falls back to first eligible turn if previous split target is no longer interior
    expect(resolveNextSplitAfterTurnId(eligible, "t-3", false)).toBe("t-1");
    // Switching chapters resets to the first eligible turn even if the previous id matched
    expect(resolveNextSplitAfterTurnId(eligible, "t-2", true)).toBe("t-1");
    expect(resolveNextSplitAfterTurnId([], "t-2", false)).toBe("");
  });

  it("shouldResetChapterUiState and resolveChapterRegenMetadata handle mount, chapter switches, null, and in-place updates", () => {
    // Initial mount or unchanged selection preserves initialIsEditing/unsaved banners
    expect(shouldResetChapterUiState(CHAPTER_1.id, CHAPTER_1.id)).toBe(false);
    expect(shouldResetChapterUiState(null, null)).toBe(false);
    // Switching chapters or clearing selection (e.g., last chapter deleted) triggers UI reset
    expect(shouldResetChapterUiState(CHAPTER_1.id, "chap-2")).toBe(true);
    expect(shouldResetChapterUiState(CHAPTER_1.id, null)).toBe(true);
    expect(shouldResetChapterUiState(null, CHAPTER_1.id)).toBe(true);

    // In-place chapter regeneration/metadata update syncs regen controls
    const synced = resolveChapterRegenMetadata({
      ...CHAPTER_1,
      pov_mode: "first_person",
      length_preset: "concise",
      steering_note: "Focus on dockside tensions",
    });
    expect(synced).toEqual({
      povMode: "first_person",
      lengthPreset: "concise",
      steeringNote: "Focus on dockside tensions",
      regenRouteOverride: "auto",
    });
    expect(resolveChapterRegenMetadata(null)).toBeNull();
  });
});
