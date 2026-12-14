import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { CampaignChapterRecord, CampaignStateBundle, GmChapterProposal } from "../../types";
import {
  canConfirmChapterProposal,
  computeLineDiffOps,
  hasChapterMentionOrText,
  validateChapterInlineEdit,
} from "../../utils/gmChapterDiff";
import { ChapterCard } from "../chat/ChapterCard";
import { GmChapterProposalCard } from "../chat/GmChapterProposalCard";
import { GmTalkDrawer } from "../chat/GmTalkDrawer";
import { StoryChaptersTab } from "../story/StoryChaptersTab";
import { resolveCachedChapterProse } from "../story/useLazyChapterProse";

const BASE_CHAPTER: CampaignChapterRecord = {
  id: "chap_1",
  campaign_id: "camp_1",
  start_turn_id: "turn_0",
  end_turn_id: "turn_2",
  title: "Rain at the Gate",
  summary: "Kira clears customs.",
  novel_prose: "Rain fell on the gate.\n\nKira checked the brass manifest.",
  status: "ready",
  user_edited: false,
  pov_mode: "third_person",
  length_preset: "standard",
  steering_note: "",
  prose_model_name: null,
  created_at: "2026-12-12T10:00:00Z",
  updated_at: "2026-12-12T10:05:00Z",
  chapter_number: 1,
  start_turn_depth: 0,
  end_turn_depth: 2,
  turn_count: 3,
  is_latest_on_branch: true,
  prose_loaded: true,
  has_prose: true,
};

const SAMPLE_PROPOSAL: GmChapterProposal = {
  id: "chprop_1",
  status: "pending",
  chapter_id: "chap_1",
  chapter_number: 1,
  chapter_title: "Rain at the Gate",
  start_turn_depth: 0,
  end_turn_depth: 2,
  snapshot_hash: "abc123",
  rationale: "Align manifest material with Turn #1.",
  changes: [
    {
      change_id: "chg_01",
      field: "title",
      label: "Chapter Title",
      before_text: "Rain at the Gate",
      after_text: "Storm at the Gate",
      applied: false,
    },
    {
      change_id: "chg_02",
      field: "prose_hunk",
      label: "Prose Edit #1 (line 3)",
      before_text: "Kira checked the brass manifest.",
      after_text: "Kira checked the titanium manifest.",
      context_before: "Rain fell on the gate.\n\n",
      context_after: "",
      rationale: "Match Turn #1",
      applied: false,
    },
  ],
  created_at: "2026-12-12T10:06:00Z",
};

describe("gmChaptersUi & helpers", () => {
  it("computes line diffs, inline validation, chapter mentions, and dirty-editor guard", () => {
    const ops = computeLineDiffOps(
      "Line A\nLine B",
      "Line A\nLine B2"
    );
    expect(ops).toEqual([
      { kind: "context", text: "Line A" },
      { kind: "removed", text: "Line B" },
      { kind: "added", text: "Line B2" },
    ]);

    expect(validateChapterInlineEdit("title", "")).toContain("empty");
    expect(validateChapterInlineEdit("title", "   \n  ")).toContain("empty");
    expect(validateChapterInlineEdit("title", "a".repeat(120))).toBeNull();
    expect(validateChapterInlineEdit("title", "a".repeat(121))).toContain("120");
    expect(validateChapterInlineEdit("summary", "   ")).toContain("empty");
    expect(validateChapterInlineEdit("summary", "a".repeat(280))).toBeNull();
    expect(validateChapterInlineEdit("summary", "a".repeat(281))).toContain("280");
    expect(validateChapterInlineEdit("novel_prose_replace", "   ")).toContain("empty");
    expect(validateChapterInlineEdit("prose_hunk", "")).toBeNull();

    expect(
      hasChapterMentionOrText("Check this", [
        { kind: "chapter", id: "chap_1", label: "Chapter 1" },
      ])
    ).toBe(true);
    expect(hasChapterMentionOrText("Inspect @chapter 2 please", [])).toBe(true);
    expect(hasChapterMentionOrText("Inspect @turn 2 please", [])).toBe(false);

    expect(canConfirmChapterProposal(SAMPLE_PROPOSAL, "chap_1")).toEqual({
      allowed: false,
      reason:
        "Chapter 1 has unsaved edits open in Story. Save or discard them before applying Neuromancer's changes.",
    });
    expect(canConfirmChapterProposal(SAMPLE_PROPOSAL, "chap_2")).toEqual({
      allowed: true,
      reason: null,
    });
  });

  it("invalidates stale useLazyChapterProse cache entries when updated_at changes", () => {
    const cache = {
      chap_1: {
        updatedAt: "2026-12-12T10:05:00Z",
        prose: "Old cached prose",
      },
    };
    const slimOlder = {
      ...BASE_CHAPTER,
      novel_prose: "",
      prose_loaded: false,
    };
    expect(resolveCachedChapterProse(slimOlder, cache)).toEqual({
      cachedProse: "Old cached prose",
      resolvedProse: "Old cached prose",
    });

    const slimUpdated = {
      ...BASE_CHAPTER,
      updated_at: "2026-12-12T10:09:00Z",
      novel_prose: "",
      prose_loaded: false,
    };
    expect(resolveCachedChapterProse(slimUpdated, cache)).toEqual({
      cachedProse: undefined,
      resolvedProse: "",
    });

    const fullLoaded = {
      ...BASE_CHAPTER,
      novel_prose: "Fresh full server prose",
      prose_loaded: true,
    };
    expect(resolveCachedChapterProse(fullLoaded, cache).resolvedProse).toBe(
      "Fresh full server prose"
    );
  });

  it("renders GmChapterProposalCard with diff hunks, checkboxes, error banner, status badges, and Open Chapter link", () => {
    const html = renderToStaticMarkup(
      <GmChapterProposalCard
        proposal={SAMPLE_PROPOSAL}
        error="Chapter 1 has unsaved edits open in Story."
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
        onOpenChapter={vi.fn()}
      />
    );
    expect(html).toContain("Chapter 1");
    expect(html).toContain("Rain at the Gate");
    expect(html).toContain("Storm at the Gate");
    expect(html).toContain("Kira checked the brass manifest.");
    expect(html).toContain("Kira checked the titanium manifest.");
    expect(html).toContain("Apply Selected (2)");
    expect(html).toContain("Open Chapter");
    expect(html).toContain("Chapter 1 has unsaved edits open in Story.");

    const partialConfirmed: GmChapterProposal = {
      ...SAMPLE_PROPOSAL,
      status: "confirmed",
      changes: [
        { ...SAMPLE_PROPOSAL.changes[0], applied: true },
        { ...SAMPLE_PROPOSAL.changes[1], applied: false },
      ],
    };
    const confirmedHtml = renderToStaticMarkup(
      <GmChapterProposalCard
        proposal={partialConfirmed}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
        onOpenChapter={vi.fn()}
      />
    );
    expect(confirmedHtml).toContain("Applied (1/2)");
    expect(confirmedHtml).toContain("Open Chapter");
    expect(confirmedHtml).not.toContain("gm-chapter-proposal-footer");

    const cancelledHtml = renderToStaticMarkup(
      <GmChapterProposalCard
        proposal={{ ...SAMPLE_PROPOSAL, status: "cancelled" }}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
        onOpenChapter={vi.fn()}
      />
    );
    expect(cancelledHtml).toContain("Dismissed");
    expect(cancelledHtml).toContain("Open Chapter");
    expect(cancelledHtml).not.toContain("gm-chapter-proposal-footer");
    expect(html.match(/Open Chapter/g)?.length).toBe(1);
  });

  it("renders GmTalkDrawer Chapter Model header Switch Back pill, pre-send prompt, hint, and warnings", () => {
    const baseDrawer = (
      <GmTalkDrawer
        campaignTitle="Arcadia Run"
        worldName="Arcadia"
        unlockLore={false}
        isClosing={false}
        isExpanded={false}
        isCampaignStreaming={false}
        messages={[]}
        isLoading={false}
        isStreaming={false}
        streamingText=""
        streamingSources={[]}
        error={null}
        clearConfirm={false}
        isClearing={false}
        copiedId={null}
        expandedSources={{}}
        modelMeta={{
          role: "primary",
          modelName: "fast-8b",
          temperature: 0.5,
          maxTokens: 1024,
          toolsEnabled: true,
          modelOverride: "chapter",
          chapterModelAvailable: true,
          chapterModelName: "literary-32k",
        }}
        modelOverride="chapter"
        showChapterSwitchPrompt={true}
        pendingChapterSwitch={{
          text: "Review @Chapter 1",
          mentions: [{ kind: "chapter", id: "chap_1", label: "Chapter 1" }],
          clearDraftOnSend: true,
        }}
        toolsUnsupportedNotice="Chapter Model does not support native tools."
        readOnlyChapterNotice="GM Agentic Tools are off."
        onInsertAtTrigger={vi.fn()}
        onClearChat={vi.fn()}
        onCopyMessage={vi.fn()}
        onToggleSources={vi.fn()}
        onDismissError={vi.fn()}
        onToggleExpanded={vi.fn()}
        onMinimize={vi.fn()}
        onSwitchBackToDefaultModel={vi.fn()}
        onConfirmUseChapterModel={vi.fn()}
        onKeepDefaultModel={vi.fn()}
      />
    );
    const html = renderToStaticMarkup(baseDrawer);
    expect(html).toContain("Chapter Model · literary-32k");
    expect(html).toContain("Switch Back");
    expect(html).toContain("Use Chapter Model &amp; Send");
    expect(html).toContain("Keep fast-8b &amp; Send");
    expect(html).toContain("Chapter Model does not support native tools.");
    expect(html).toContain("GM Agentic Tools are off.");

    const defaultDrawerHtml = renderToStaticMarkup(
      <GmTalkDrawer
        campaignTitle="Arcadia Run"
        worldName="Arcadia"
        unlockLore={false}
        isClosing={false}
        isExpanded={false}
        isCampaignStreaming={false}
        messages={[]}
        isLoading={false}
        isStreaming={false}
        streamingText=""
        streamingSources={[]}
        error={null}
        clearConfirm={false}
        isClearing={false}
        copiedId={null}
        expandedSources={{}}
        modelMeta={{
          role: "primary",
          modelName: "fast-8b",
          temperature: 0.5,
          maxTokens: 1024,
          toolsEnabled: true,
          modelOverride: "default",
          chapterModelAvailable: true,
          chapterModelName: "literary-32k",
        }}
        modelOverride="default"
        showChapterSwitchPrompt={false}
        chapterModelHint={{ model_name: "literary-32k" }}
        onInsertAtTrigger={vi.fn()}
        onClearChat={vi.fn()}
        onCopyMessage={vi.fn()}
        onToggleSources={vi.fn()}
        onDismissError={vi.fn()}
        onToggleExpanded={vi.fn()}
        onMinimize={vi.fn()}
        onSwitchToChapterModel={vi.fn()}
        onDismissChapterModelHint={vi.fn()}
      />
    );
    expect(defaultDrawerHtml).toContain("Switch to Chapter Model");
    expect(defaultDrawerHtml).toContain("Use Chapter Model");
    expect(defaultDrawerHtml).toContain("literary-32k");
  });

  it("renders Ask Neuromancer quick action on inline ChapterCard and StoryChaptersTab", () => {
    const html = renderToStaticMarkup(
      <ChapterCard
        chapter={BASE_CHAPTER}
        isExpanded={false}
        onToggleExpand={vi.fn()}
        onOpenInStory={vi.fn()}
        onAskNeuromancer={vi.fn()}
      />
    );
    expect(html).toContain("Ask Neuromancer");
    expect(html).toContain('data-chapter-ask-gm="chap_1"');

    const bundle = {
      campaign: {
        id: "camp_1",
        name: "Arcadia Run",
        world_id: "world_1",
        world_name: "Arcadia",
        character_id: "char_1",
        active_leaf_turn_id: "turn_2",
        world_settings: { unlock_lore: false },
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:05:00Z",
      },
      world: null,
      active_location: {
        id: "loc_1",
        name: "Gate",
        summary: "",
        description: "",
        environmental_tags: [],
        lore_nodes: [],
      },
      present_character_ids: [],
      character_records: {},
      character_states: {},
      current_world_snapshot: {
        turn_id: "turn_2",
        active_location_id: "loc_1",
        world_timestamp: "Day 1",
        campaign_elapsed_minutes: 10,
        scene_flags: [],
      },
      active_branch_turns: [],
      all_turn_nodes: [],
      episodic_chunks: [],
      visible_locations: [],
      visible_edges: [],
      world_lore_nodes: [],
      chapters: [BASE_CHAPTER],
    } as unknown as CampaignStateBundle;

    const storyHtml = renderToStaticMarkup(
      <StoryChaptersTab
        bundle={bundle}
        selectedChapterId={BASE_CHAPTER.id}
        onSelectChapterId={vi.fn()}
        onAskNeuromancerChapter={vi.fn()}
      />
    );
    expect(storyHtml).toContain("Ask Neuromancer");
    expect(storyHtml).toContain('data-story-chapter-ask-gm="chap_1"');
  });
});
