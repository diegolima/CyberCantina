import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  EpisodicChunkRecord,
  LocationNode,
  TurnDeletePreviewResponse,
  TurnNodeRecord,
  WorldRecord,
  WorldStateSnapshot,
} from "../../types";
import { BranchGraphCanvas } from "../story/BranchGraphCanvas";
import { buildBranchGraphModel } from "../story/branchGraphLayout";
import { BranchGraphDeleteModal } from "../story/branchGraph/BranchGraphDeleteModal";
import { BranchGraphDetailBar } from "../story/branchGraph/BranchGraphOverlays";
import {
  buildDeleteHighlightSets,
  isDeletableBranchGraphNode,
  resolvePostDeleteSelectionId,
  shouldHandleBranchGraphDeleteKey,
} from "../story/branchGraph/branchGraphDeleteHelpers";
import { BranchGraphSvgStage } from "../story/branchGraph/BranchGraphSvgStage";

const LOC_BAR: LocationNode = {
  id: "loc-bar",
  world_id: "w-1",
  name: "Neon Cantina",
  summary: "Chrome bar hub.",
  description: "Rain-streaked chrome counter.",
  environmental_tags: ["hub"],
  is_starting_location: true,
  lore_nodes: [],
  ui_x: 100,
  ui_y: 100,
  is_visited: true,
};

const LOC_ALLEY: LocationNode = {
  id: "loc-alley",
  world_id: "w-1",
  name: "Cargo Alley",
  summary: "Side alley.",
  description: "Steaming vents.",
  environmental_tags: ["alley"],
  is_starting_location: false,
  lore_nodes: [],
  ui_x: 240,
  ui_y: 100,
  is_visited: true,
};

const WORLD: WorldRecord = {
  id: "w-1",
  name: "Night Sector",
  global_rules: {
    genre: "cyberpunk",
    tone: "noir",
    setting_overview: "Neon rain city.",
    tech_or_magic_rules: "Street chrome.",
    starting_timestamp: "Day 1 20:00",
  },
  locations: [LOC_BAR, LOC_ALLEY],
  edges: [],
  lore_nodes: [],
  created_at: "2026-01-01T00:00:00Z",
};

const CHAR_KIRA: CharacterRecord = {
  id: "char-kira",
  version: 1,
  world_id: "w-1",
  name: "Kira Vance",
  tagline: "Ex-corp fixer",
  physical_appearance: "Trenchcoat",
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

function makeTurn(opts: {
  id: string;
  parentId: string | null;
  depth: number;
  userMessage?: string;
  actorId?: string;
  locationId?: string;
}): TurnNodeRecord {
  const locId = opts.locationId ?? LOC_BAR.id;
  const ws: WorldStateSnapshot = {
    turn_id: opts.id,
    world_timestamp: `Day 1 20:${String(opts.depth).padStart(2, "0")}`,
    active_location_id: locId,
    scene_flags: [],
    campaign_elapsed_minutes: opts.depth * 5,
    visited_location_ids: [LOC_BAR.id, locId],
    parties: [],
  };
  const cs: CharacterStateSnapshot = {
    turn_id: opts.id,
    character_id: CHAR_KIRA.id,
    current_location_id: locId,
    mood_label: "alert",
    valence: 0.1,
    arousal: 0.3,
    active_want: "close the deal",
    active_plan: "watch the door",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  return {
    id: opts.id,
    campaign_id: "camp-1",
    parent_turn_id: opts.parentId,
    depth_index: opts.depth,
    user_message: opts.userMessage ?? (opts.depth === 0 ? "" : `Prompt ${opts.id}`),
    actor_id: opts.actorId ?? CHAR_KIRA.id,
    raw_prose: `Narrative prose for ${opts.id}.`,
    cognition: {
      recall: "",
      feeling: "alert",
      want: "close the deal",
      plan: "watch the door",
      valence: 0.1,
      arousal: 0.3,
    },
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
      active_speaker_id: opts.actorId ?? CHAR_KIRA.id,
      speaker_order: [CHAR_KIRA.id],
    },
    post_turn: null,
    world_snapshot: ws,
    character_state: cs,
    character_states: { [CHAR_KIRA.id]: cs },
    recalled_items: [],
    created_at: `2026-01-01T00:${String(opts.depth).padStart(2, "0")}:00Z`,
  };
}

function makeBundle(
  allTurns: TurnNodeRecord[],
  activeBranchTurns: TurnNodeRecord[],
  episodicChunks: EpisodicChunkRecord[] = []
): CampaignStateBundle {
  const leaf = activeBranchTurns[activeBranchTurns.length - 1];
  return {
    campaign: {
      id: "camp-1",
      name: "Operation Glass Horizon",
      world_id: WORLD.id,
      character_id: CHAR_KIRA.id,
      participant_character_ids: [CHAR_KIRA.id],
      active_leaf_turn_id: leaf.id,
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: activeBranchTurns,
    all_turn_nodes: allTurns,
    current_world_snapshot: leaf.world_snapshot,
    current_character_state: leaf.character_state!,
    character_states: leaf.character_states,
    character_records: { [CHAR_KIRA.id]: CHAR_KIRA },
    present_character_ids: [CHAR_KIRA.id],
    active_location: LOC_BAR,
    neighbor_locations: [],
    visible_locations: [LOC_BAR, LOC_ALLEY],
    visible_edges: [],
    episodic_chunks: episodicChunks,
    all_episodic_chunks: episodicChunks,
  };
}

describe("Branch Graph subtree delete helpers & modal", () => {
  const noop = () => {};

  it("shows Delete… on non-root turns/waypoints/swipes and omits it on Turn #0, collapsed Episodes, or without handler", () => {
    const t0 = makeTurn({ id: "t0", parentId: null, depth: 0 });
    const t1 = makeTurn({ id: "t1", parentId: "t0", depth: 1 });
    const wp = makeTurn({
      id: "wp2",
      parentId: "t1",
      depth: 2,
      actorId: "__arrival__",
      locationId: LOC_ALLEY.id,
      userMessage: "",
    });
    const t3 = makeTurn({ id: "t3", parentId: "wp2", depth: 3 });
    const t3Primary = makeTurn({ id: "t3_alt", parentId: "wp2", depth: 3, userMessage: "Swipe prompt" });
    const t3Swipe = makeTurn({ id: "t3_sw", parentId: "wp2", depth: 3, userMessage: "Swipe prompt" });
    const epChunk: EpisodicChunkRecord = {
      id: "ep_1",
      campaign_id: "camp-1",
      start_turn_depth: 1,
      end_turn_depth: 2,
      leaf_turn_id: "wp2",
      title: "Alley Arrival",
      synopsis_text: "Moved to alley.",
      summary_text: "Moved to alley.",
      keywords: [],
      witness_character_ids: [],
      salience_score: 5,
      created_at: "2026-01-01T00:02:00Z",
    };
    const bundle = makeBundle([t0, t1, wp, t3, t3Swipe, t3Primary], [t0, t1, wp, t3], [epChunk]);

    // Standard turn -> Delete… rendered
    const turnHtml = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="t3"
        onZoomToTurn={noop}
        onSwitchTimeline={noop}
        onBranchFromTurn={noop}
        onDeleteTurnSubtree={vi.fn()}
      />
    );
    expect(turnHtml).toContain('data-branch-delete-btn="true"');

    // Waypoint (when episode expanded) -> Delete… rendered
    const wpHtml = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="wp2"
        initialEpisodeExpandOverrides={{ "episode:ep_1": true }}
        onZoomToTurn={noop}
        onSwitchTimeline={noop}
        onBranchFromTurn={noop}
        onDeleteTurnSubtree={vi.fn()}
      />
    );
    expect(wpHtml).toContain('data-branch-delete-btn="true"');

    // Expanded unfollowed swipe node -> BranchGraphDetailBar explicitly targets t3_sw and renders Delete…
    const swModel = buildBranchGraphModel({
      allTurns: bundle.all_turn_nodes,
      activeBranchTurns: bundle.active_branch_turns,
      activeLeafId: bundle.campaign.active_leaf_turn_id,
      episodicChunks: bundle.episodic_chunks,
      allEpisodicChunks: bundle.all_episodic_chunks,
      showAllSwipes: true,
    });
    const swNode = swModel.nodeById["t3_sw"];
    expect(swNode?.isExpandedSwipe).toBe(true);
    const swHtml = renderToStaticMarkup(
      <BranchGraphDetailBar
        selectedNode={swNode}
        selectedEpisodeGroup={null}
        selectedEpisodeVariantInfo={null}
        isMutatingLocked={false}
        isSwitching={false}
        showAllSwipes={true}
        expandedAnchors={new Set()}
        onStepEpisodeVariant={noop}
        onToggleEpisodeExpanded={noop}
        onSwitchTimeline={noop}
        onZoomToTurn={noop}
        onBranchFromTurn={noop}
        onToggleExpandedAnchor={noop}
        onRequestDelete={vi.fn()}
      />
    );
    expect(swHtml).toContain('data-selected-turn-id="t3_sw"');
    expect(swHtml).toContain('data-branch-delete-btn="true"');

    // Turn #0 -> Delete… omitted
    const rootHtml = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="t0"
        onZoomToTurn={noop}
        onSwitchTimeline={noop}
        onBranchFromTurn={noop}
        onDeleteTurnSubtree={vi.fn()}
      />
    );
    expect(rootHtml).not.toContain('data-branch-delete-btn="true"');

    // Collapsed episode card -> Delete… omitted
    const epHtml = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="episode:ep_1"
        onZoomToTurn={noop}
        onSwitchTimeline={noop}
        onBranchFromTurn={noop}
        onDeleteTurnSubtree={vi.fn()}
      />
    );
    expect(epHtml).not.toContain('data-branch-delete-btn="true"');

    // Without handler -> Delete… omitted
    const noHandlerHtml = renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="t3"
        onZoomToTurn={noop}
        onSwitchTimeline={noop}
        onBranchFromTurn={noop}
      />
    );
    expect(noHandlerHtml).not.toContain('data-branch-delete-btn="true"');
  });

  it("guards Delete/Backspace keyboard shortcuts across inputs, modifiers, locks, and ineligible nodes", () => {
    const t0 = makeTurn({ id: "t0", parentId: null, depth: 0 });
    const t1 = makeTurn({ id: "t1", parentId: "t0", depth: 1 });
    const epChunk: EpisodicChunkRecord = {
      id: "ep_1",
      campaign_id: "camp-1",
      start_turn_depth: 1,
      end_turn_depth: 1,
      leaf_turn_id: "t1",
      title: "Opening",
      synopsis_text: "Opening.",
      summary_text: "Opening.",
      keywords: [],
      witness_character_ids: [],
      salience_score: 5,
      created_at: "2026-01-01T00:01:00Z",
    };
    const t2 = makeTurn({ id: "t2", parentId: "t1", depth: 2 });
    const model = buildBranchGraphModel({
      allTurns: [t0, t1, t2],
      activeBranchTurns: [t0, t1, t2],
      activeLeafId: "t2",
      episodicChunks: [epChunk],
      allEpisodicChunks: [epChunk],
      episodeExpandOverrides: {},
    });

    const nodeT2 = model.nodeById["t2"];
    const nodeT0 = model.nodeById["t0"];
    const nodeEp = model.nodeById["episode:ep_1"];

    expect(isDeletableBranchGraphNode(nodeT2)).toBe(true);
    expect(isDeletableBranchGraphNode(nodeT0)).toBe(false);
    expect(isDeletableBranchGraphNode(nodeEp)).toBe(false);

    const baseOpts = {
      canDelete: true,
      isMutatingLocked: false,
      isSwitching: false,
      isDeleteModalOpen: false,
      selectedNode: nodeT2,
    };

    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        baseOpts
      )
    ).toBe(true);
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Backspace", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        baseOpts
      )
    ).toBe(true);

    // Block inputs, textareas, selects, contenteditable
    for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) {
      expect(
        shouldHandleBranchGraphDeleteKey(
          { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: { tagName } as unknown as EventTarget },
          baseOpts
        )
      ).toBe(false);
    }
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: { tagName: "DIV", isContentEditable: true } as unknown as EventTarget },
        baseOpts
      )
    ).toBe(false);

    // Block modifiers, locked state, open modal, Turn #0, and Episode node
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: true, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        baseOpts
      )
    ).toBe(false);
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        { ...baseOpts, isMutatingLocked: true }
      )
    ).toBe(false);
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        { ...baseOpts, isDeleteModalOpen: true }
      )
    ).toBe(false);
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        { ...baseOpts, selectedNode: nodeT0 }
      )
    ).toBe(false);
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: null },
        { ...baseOpts, selectedNode: nodeEp }
      )
    ).toBe(false);

    // Block foreign [role="dialog"] targets that do not contain stageElement; allow host dialog containing stageElement
    const stageEl = {} as Element;
    const foreignDialogTarget = {
      tagName: "DIV",
      closest: (sel: string) =>
        sel === '[role="dialog"]' ? { contains: () => false } : null,
    } as unknown as EventTarget;
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: foreignDialogTarget },
        { ...baseOpts, stageElement: stageEl }
      )
    ).toBe(false);

    const hostDialogTarget = {
      tagName: "DIV",
      closest: (sel: string) =>
        sel === '[role="dialog"]' ? { contains: (el: unknown) => el === stageEl } : null,
    } as unknown as EventTarget;
    expect(
      shouldHandleBranchGraphDeleteKey(
        { key: "Delete", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, defaultPrevented: false, target: hostDialogTarget },
        { ...baseOpts, stageElement: stageEl }
      )
    ).toBe(true);
  });

  it("highlights deleted turns, collapsed episodes, and incoming edges WITHOUT painting surviving outgoing edges", () => {
    const t0 = makeTurn({ id: "t0", parentId: null, depth: 0 });
    const t1 = makeTurn({ id: "t1", parentId: "t0", depth: 1 });
    const t2 = makeTurn({ id: "t2", parentId: "t1", depth: 2 });
    const t3 = makeTurn({ id: "t3", parentId: "t2", depth: 3 }); // active leaf outside ep
    const alt2 = makeTurn({ id: "alt2", parentId: "t1", depth: 2 }); // alt branch inside/exiting ep? let's branch alt3 off t1 inside ep
    const alt3 = makeTurn({ id: "alt3", parentId: "alt2", depth: 3 });
    const altWp = makeTurn({
      id: "alt_wp",
      parentId: "alt3",
      depth: 4,
      actorId: "__arrival__",
      locationId: LOC_ALLEY.id,
      userMessage: "",
    });

    const epChunk: EpisodicChunkRecord = {
      id: "ep_1",
      campaign_id: "camp-1",
      start_turn_depth: 1,
      end_turn_depth: 2,
      leaf_turn_id: "t2",
      title: "First Episode",
      synopsis_text: "Setup.",
      summary_text: "Setup.",
      keywords: [],
      witness_character_ids: [],
      salience_score: 5,
      created_at: "2026-01-01T00:02:00Z",
    };

    const model = buildBranchGraphModel({
      allTurns: [t0, t1, t2, t3, alt2, alt3, altWp],
      activeBranchTurns: [t0, t1, t2, t3],
      activeLeafId: "t3",
      episodicChunks: [epChunk],
      allEpisodicChunks: [epChunk],
      // Collapse ep_1 explicitly so t1 & t2 live inside episode:ep_1 while t3 exits it
      episodeExpandOverrides: { "episode:ep_1": false },
    });

    const hl = buildDeleteHighlightSets(model, ["alt2", "alt3", "alt_wp"]);
    expect(hl.nodeIds.has("alt2")).toBe(true);
    expect(hl.nodeIds.has("alt3")).toBe(true);
    expect(hl.nodeIds.has("alt_wp")).toBe(true);
    expect(hl.episodeIds.size).toBe(0);

    // Partially-deleted collapsed episode: deletedTurnIds includes alt_wp waypoint + alt2..alt3 + t1
    const partialEpHl = buildDeleteHighlightSets(model, ["t1", "alt2", "alt3", "alt_wp"]);
    expect(partialEpHl.episodeIds.has("episode:ep_1")).toBe(true);
    const survivingOutgoingEdge = model.edges.find(
      (e) => e.fromId === "episode:ep_1" && e.toId === "t3"
    );
    expect(survivingOutgoingEdge).toBeDefined();
    // Surviving outgoing edge MUST NOT be highlighted just because fromId is a highlighted episode
    expect(partialEpHl.edgeIds.has(survivingOutgoingEdge!.id)).toBe(false);
    // Edge into alt2 IS highlighted because toId (alt2) is highlighted
    const prunedBranchEdge = model.edges.find((e) => e.toId === "alt2");
    expect(prunedBranchEdge).toBeDefined();
    expect(partialEpHl.edgeIds.has(prunedBranchEdge!.id)).toBe(true);

    // Verify SSR stage markup renders rose highlights & delete arrow marker
    const svgHtml = renderToStaticMarkup(
      <BranchGraphSvgStage
        stageRef={{ current: null }}
        model={model}
        pan={{ x: 0, y: 0 }}
        zoom={1}
        isPanning={false}
        effectiveSelectedId="alt2"
        selectedPath={{ nodeIds: new Set(), edgeIds: new Set() }}
        deleteHighlightSets={partialEpHl}
        expandedAnchors={new Set()}
        showAllSwipes={false}
        isMutatingLocked={false}
        getActiveVariant={() => ({
          index: 0,
          variant: {
            kind: "active",
            chunkId: "ep_1",
            title: "First Episode",
            synopsis: "Setup.",
            summaryText: "Setup.",
            rangeLabel: "Turns 1–2",
            sourceLabel: null,
            leafTurnId: "t2",
          },
        })}
        onWheel={noop}
        onPointerDown={noop}
        onPointerMove={noop}
        onPointerUp={noop}
        onSelectNode={noop}
        onToggleEpisodeExpanded={noop}
        onStepEpisodeVariant={noop}
        onToggleExpandedAnchor={noop}
        onSwitchTimeline={noop}
      />
    );
    expect(svgHtml).toContain('id="branch-arrow-delete"');
    expect(svgHtml).toContain('class="branch-edge branch-edge--delete"');
    expect(svgHtml).toContain('data-delete-highlighted="true"');
    expect(svgHtml).toMatch(/data-graph-node-id="alt_wp"[^>]*data-delete-highlighted="true"/);
  });

  it("maps collapsed surviving_parent_turn_id to its containing Episode on post-delete selection", () => {
    const t0 = makeTurn({ id: "t0", parentId: null, depth: 0 });
    const t1 = makeTurn({ id: "t1", parentId: "t0", depth: 1 });
    const t2 = makeTurn({ id: "t2", parentId: "t1", depth: 2 });
    const t3 = makeTurn({ id: "t3", parentId: "t2", depth: 3 });
    const epChunk: EpisodicChunkRecord = {
      id: "ep_1",
      campaign_id: "camp-1",
      start_turn_depth: 1,
      end_turn_depth: 2,
      leaf_turn_id: "t2",
      title: "First Episode",
      synopsis_text: "Setup.",
      summary_text: "Setup.",
      keywords: [],
      witness_character_ids: [],
      salience_score: 5,
      created_at: "2026-01-01T00:02:00Z",
    };
    const updatedBundle = makeBundle([t0, t1, t2, t3], [t0, t1, t2, t3], [epChunk]);

    // When t1 is inside collapsed episode:ep_1, resolvePostDeleteSelectionId returns episode:ep_1 (not t3)
    expect(
      resolvePostDeleteSelectionId(
        { surviving_parent_turn_id: "t1" },
        updatedBundle,
        { "episode:ep_1": false }
      )
    ).toBe("episode:ep_1");

    // When expanded, returns t1 directly
    expect(
      resolvePostDeleteSelectionId(
        { surviving_parent_turn_id: "t1" },
        updatedBundle,
        { "episode:ep_1": true }
      )
    ).toBe("t1");
  });

  it("renders BranchGraphDeleteModal across loading, errors, active rollback, bookmarks, scope switch, and chapter blocks", () => {
    const t0 = makeTurn({ id: "t0", parentId: null, depth: 0 });
    const t1 = makeTurn({ id: "t1", parentId: "t0", depth: 1 });
    const model = buildBranchGraphModel({
      allTurns: [t0, t1],
      activeBranchTurns: [t0, t1],
      activeLeafId: "t1",
    });
    const targetNode = model.nodeById["t1"];

    // 1. Loading state
    const loadingHtml = renderToStaticMarkup(
      <BranchGraphDeleteModal
        isOpen={true}
        targetNode={targetNode}
        preview={null}
        isLoadingPreview={true}
        previewError={null}
        deleteError={null}
        scope="subtree"
        isDeleting={false}
        onScopeChange={noop}
        onCancel={noop}
        onConfirm={noop}
      />
    );
    expect(loadingHtml).toContain("Calculating blast radius across timelines");
    expect(loadingHtml).toContain("disabled");

    // 2. Preview + delete error + rollback + bookmarks + scope toggle + chapter block
    const preview: TurnDeletePreviewResponse = {
      target_turn_id: "t1",
      effective_root_turn_id: "t1",
      effective_root_depth: 1,
      surviving_parent_turn_id: "t0",
      surviving_parent_depth: 0,
      scope: "subtree",
      can_prune_whole_branch: true,
      prune_branch_root_turn_id: "t1",
      prune_branch_root_depth: 1,
      can_delete: false,
      total_turn_count: 4,
      visible_turn_count: 3,
      hidden_swipe_count: 1,
      active_branch_turn_count: 2,
      alternate_branch_turn_count: 2,
      affects_active_timeline: true,
      rollback_target_turn_id: "t0",
      rollback_target_depth: 0,
      removed_tip_count: 2,
      removed_alternate_tip_count: 1,
      deleted_turn_ids: ["t1", "t2", "t3", "sw1"],
      bookmarked_turns: [
        {
          turn_id: "t2",
          depth_index: 2,
          user_note: "Remember this clue",
          notable_event_summary: "",
        },
      ],
      blocking_chapters: [
        {
          chapter_id: "chap_1",
          title: "Neon Prelude",
          start_turn_depth: 0,
          end_turn_depth: 3,
          end_turn_id: "t3",
          user_edited: true,
          is_on_active_timeline: false,
        },
      ],
      major_event_count: 1,
      improvised_location_count: 1,
      improvised_lore_count: 2,
      gm_message_count: 1,
      episodic_chunk_count: 1,
    };

    const fullHtml = renderToStaticMarkup(
      <BranchGraphDeleteModal
        isOpen={true}
        targetNode={targetNode}
        preview={preview}
        isLoadingPreview={false}
        previewError="Transient preview warning"
        deleteError="Chapter conflict 409"
        scope="subtree"
        isDeleting={false}
        onScopeChange={noop}
        onCancel={noop}
        onConfirm={noop}
      />
    );

    expect(fullHtml).toContain("Prune entire alternate branch back to fork");
    expect(fullHtml).toContain("Active timeline rollback:");
    expect(fullHtml).toContain("Turn #0");
    expect(fullHtml).toContain("Remember this clue");
    expect(fullHtml).toContain("Neon Prelude");
    expect(fullHtml).toContain("Alternate Branch · Edited");
    expect(fullHtml).toContain("Transient preview warning");
    expect(fullHtml).toContain("Chapter conflict 409");
    expect(fullHtml).toContain("Delete 4 turns");
    // Confirm button is disabled when blocking_chapters is non-empty
    expect(fullHtml).toMatch(/disabled=""[^>]*data-branch-delete-confirm="true"/);

    // Confirm button MUST stay disabled when previewError is set even if preview.can_delete is true
    const cleanPreview: TurnDeletePreviewResponse = {
      ...preview,
      can_delete: true,
      blocking_chapters: [],
    };
    const previewErrHtml = renderToStaticMarkup(
      <BranchGraphDeleteModal
        isOpen={true}
        targetNode={targetNode}
        preview={cleanPreview}
        isLoadingPreview={false}
        previewError="Failed to refresh branch preview"
        deleteError={null}
        scope="subtree"
        isDeleting={false}
        onScopeChange={noop}
        onCancel={noop}
        onConfirm={noop}
      />
    );
    expect(previewErrHtml).toMatch(/disabled=""[^>]*data-branch-delete-confirm="true"/);

    // Confirm button MUST stay disabled when preview.scope mismatches selected scope (stale preview)
    const staleScopeHtml = renderToStaticMarkup(
      <BranchGraphDeleteModal
        isOpen={true}
        targetNode={targetNode}
        preview={cleanPreview}
        isLoadingPreview={false}
        previewError={null}
        deleteError={null}
        scope="branch"
        isDeleting={false}
        onScopeChange={noop}
        onCancel={noop}
        onConfirm={noop}
      />
    );
    expect(staleScopeHtml).toMatch(/disabled=""[^>]*data-branch-delete-confirm="true"/);
  });
});
