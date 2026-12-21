import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  ProseDiagnosticsResponse,
  ProseReplacePreviewResponse,
  TurnNodeRecord,
  TurnProsePatchRecord,
} from "../../../types";
import { patchTurnProseEditsInBundle } from "../../../utils/turnDelta";
import { countTurnDescendantBranches } from "../../../utils/turnTree";
import { ContextHealthProseTab } from "../ContextHealthProseTab";
import { TurnFooterBar } from "../turnCard/TurnFooterBar";
import { TurnProseEditor } from "../turnCard/TurnProseEditor";
import { ProseReplacePanel } from "../proseDiagnostics/ProseReplacePanel";
import {
  buildApplyEditsPayload,
  buildCheckedPreviewTurnIds,
  countSelectedMatches,
} from "../proseDiagnostics/proseReplaceHelpers";

function makeBundle(): CampaignStateBundle {
  const loc: LocationNode = {
    id: "loc_1",
    world_id: "w_1",
    name: "Cantina",
    summary: "Neon bar",
    description: "Humid air.",
    environmental_tags: [],
    is_starting_location: true,
  };
  const char: CharacterRecord = {
    id: "c_1",
    version: 1,
    world_id: "w_1",
    name: "Kira",
    tagline: "Fixer",
    physical_appearance: "Jacket",
    core_persona: "Sharp",
    communication_style: ["dry"],
    quirks_flaws: [],
    moral_code: ["Pragmatic"],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0.1,
      arousal: 0.3,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Watch",
      default_plan: "Wait",
    },
    voice_anchors: [],
    equipped: [],
    inventory: [],
    memory_shards: [],
    initial_message: "Sit.",
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    pending_deletion: false,
    created_at: "2026-01-01T00:00:00Z",
  };
  const turn: TurnNodeRecord = {
    id: "t_1",
    campaign_id: "camp_1",
    parent_turn_id: "t_0",
    depth_index: 1,
    user_message: "Look around.",
    actor_id: "c_1",
    raw_prose: "Dust drifted in ozone air.",
    is_slim: true,
    speaker_display: {
      active_emotion: "alert",
      outward_demeanor: "composed",
      mood_label: "Alert",
    },
    recalled_items_count: 3,
    cognition: {
      recall: "",
      feeling: "",
      valence: 0,
      arousal: 0,
      want: "",
      plan: "",
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "observe",
      spatial_intent: "stay",
      mentioned_entities: [],
      memory_search_queries: [],
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    world_snapshot: {
      turn_id: "t_1",
      world_timestamp: "2094-01-01 20:00",
      active_location_id: "loc_1",
      scene_flags: [],
      campaign_elapsed_minutes: 5,
      visited_location_ids: ["loc_1"],
      revealed_lore_ids: [],
    },
    recalled_items: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  return {
    campaign: {
      id: "camp_1",
      name: "Test Campaign",
      world_id: "w_1",
      character_id: "c_1",
      active_leaf_turn_id: "t_1",
      created_at: "2026-01-01T00:00:00Z",
    },
    active_location: loc,
    visible_locations: [loc],
    neighbor_locations: [],
    visible_edges: [],
    present_character_ids: ["c_1"],
    character_records: { c_1: char },
    current_world_snapshot: turn.world_snapshot,
    current_character_state: {
      turn_id: "t_1",
      character_id: "c_1",
      current_location_id: "loc_1",
      mood_label: "Alert",
      valence: 0.1,
      arousal: 0.3,
      active_want: "Watch",
      active_plan: "Wait",
      relationship_notes: {},
      equipped: [],
      inventory: [],
      unlocked_persona_keys: [],
    },
    active_branch_turns: [turn],
    all_turn_nodes: [turn],
    turn_tree: [
      {
        id: "t_1",
        parent_turn_id: "t_0",
        depth_index: 1,
        actor_id: "c_1",
        created_at: "2026-01-01T00:00:00Z",
        is_bookmarked: false,
        user_message_preview: "Look around.",
        raw_prose_preview: "Dust drifted in ozone air.",
        swipe_group_key: "sg_1",
        active_location_id: "loc_1",
        world_timestamp: "2094-01-01 20:00",
        has_major_event: false,
        is_on_active_branch: true,
      },
    ],
    episodic_chunks: [],
    world_lore_nodes: [],
  };
}

describe("patchTurnProseEditsInBundle & countTurnDescendantBranches", () => {
  it("patches prose fields without overwriting slim or Fog-of-War fields", () => {
    const bundle = makeBundle();
    const patch: TurnProsePatchRecord = {
      turn_id: "t_1",
      campaign_id: "camp_1",
      depth_index: 1,
      raw_prose: "Dust drifted in salt air.",
      original_raw_prose: "Dust drifted in ozone air.",
      raw_prose_preview: "Dust drifted in salt air.",
    };
    const next = patchTurnProseEditsInBundle(bundle, [patch]);
    expect(next).not.toBeNull();
    const updatedTurn = next!.active_branch_turns[0];
    expect(updatedTurn.raw_prose).toBe("Dust drifted in salt air.");
    expect(updatedTurn.original_raw_prose).toBe("Dust drifted in ozone air.");
    expect(updatedTurn.is_slim).toBe(true);
    expect(updatedTurn.recalled_items_count).toBe(3);
    expect(updatedTurn.speaker_display?.mood_label).toBe("Alert");
    expect(next!.turn_tree?.[0].raw_prose_preview).toBe("Dust drifted in salt air.");
  });

  it("counts descendant leaf branches accurately", () => {
    const nodes = [
      { id: "r", parent_turn_id: null, depth_index: 0, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
      { id: "a", parent_turn_id: "r", depth_index: 1, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
      { id: "b1", parent_turn_id: "a", depth_index: 2, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
      { id: "b2", parent_turn_id: "a", depth_index: 2, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
      { id: "b3", parent_turn_id: "b2", depth_index: 3, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
      { id: "b4", parent_turn_id: "b2", depth_index: 3, actor_id: "c_1", created_at: "", user_message: "", raw_prose: "" },
    ] as TurnNodeRecord[];
    expect(countTurnDescendantBranches(nodes, "r")).toBe(3);
    expect(countTurnDescendantBranches(nodes, "a")).toBe(3);
    expect(countTurnDescendantBranches(nodes, "b1")).toBe(1);
    expect(countTurnDescendantBranches(nodes, "b2")).toBe(2);
  });
});

describe("TurnFooterBar & TurnProseEditor SSR", () => {
  const baseFooterProps = () => {
    const bundle = makeBundle();
    return {
      turn: bundle.active_branch_turns[0],
      bundle,
      siblings: [],
      isRoot: false,
      isLastTurn: true,
      isBusy: false,
      isDeletingTurn: false,
      isEditingThisTurn: false,
      hasActiveEditingTurn: false,
      hasDeleteLastHandler: false,
      hasDescendants: false,
      isChapterBoundaryLocked: false,
      confirmDelete: false,
      setConfirmDelete: vi.fn(),
      phase4ProgressByTurn: {},
      effectiveModelPopoverOpen: false,
      effectiveSwipePopoverOpen: false,
      onToggleModelPopover: vi.fn(),
      onCloseModelPopover: vi.fn(),
      onToggleSwipePopover: vi.fn(),
      onCloseSwipePopover: vi.fn(),
      onCheckoutTurn: vi.fn(),
      onStartEdit: vi.fn(),
      onCancelEdit: vi.fn(),
      onSwipeRegenerate: vi.fn(),
      onDeleteLast: vi.fn(),
      onOpenAgentModal: vi.fn(),
    };
  };

  it("shows Tweak, disambiguates Edit Prompt, and renders Edited + Revert pill", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <TurnFooterBar
        {...baseFooterProps()}
        showTweakButton
        isProseEdited
        onStartTweak={vi.fn()}
        onCancelTweak={vi.fn()}
        onRevertProse={vi.fn()}
      />,
    );
    expect(html).toContain(">Tweak<");
    expect(html).toContain(">Edit Prompt<");
    expect(html).toContain(">Edited<");
    expect(html).toContain(">Revert<");
  });

  it("disables Tweak with reason tooltip on rewritten POV cards and phase5_pending turns", () => {
    const htmlPov = ReactDOMServer.renderToStaticMarkup(
      <TurnFooterBar
        {...baseFooterProps()}
        showTweakButton
        tweakDisabledReason="Switch to canonical view or original POV to edit prose"
        onStartTweak={vi.fn()}
        onCancelTweak={vi.fn()}
      />,
    );
    expect(htmlPov).toContain("disabled");
    expect(htmlPov).toContain("Switch to canonical view or original POV to edit prose");

    const htmlPending = ReactDOMServer.renderToStaticMarkup(
      <TurnFooterBar
        {...baseFooterProps()}
        showTweakButton
        tweakDisabledReason="Wait for State Sync to finish before editing prose"
        onStartTweak={vi.fn()}
        onCancelTweak={vi.fn()}
      />,
    );
    expect(htmlPending).toContain("disabled");
    expect(htmlPending).toContain("Wait for State Sync to finish before editing prose");
  });

  it("hides Edited pill inside closed chapters", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <TurnFooterBar
        {...baseFooterProps()}
        showTweakButton={false}
        isProseEdited
        isInsideClosedChapter
      />,
    );
    expect(html).not.toContain("turn-edited-pill");
    expect(html).not.toContain(">Tweak<");
  });

  it("renders TurnProseEditor disclosures, shared-branch warning, Revert, and error", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <TurnProseEditor
        turnId="t_1"
        initialProse="Dust drifted."
        isEdited
        isSaving={false}
        isReverting={false}
        error="This turn is inside a closed chapter on another timeline and cannot be edited."
        sharedBranchCount={3}
        onSave={vi.fn()}
        onCancel={vi.fn()}
        onRevert={vi.fn()}
      />,
    );
    expect(html).toContain("Edits prose only");
    expect(html).toContain("Shared with 3 branches");
    expect(html).toContain("Revert to Original");
    expect(html).toContain("another timeline");
  });
});

describe("ProseReplacePanel & proseReplaceHelpers", () => {
  const samplePreview: ProseReplacePreviewResponse = {
    scope: "working_memory",
    working_memory_turns_limit: 10,
    scanned_turn_count: 4,
    skipped_closed_chapter_count: 7,
    skipped_synthetic_count: 0,
    skipped_pending_count: 0,
    total_match_count: 3,
    matches: [
      {
        turn_id: "t_2",
        depth_index: 2,
        actor_name: "Kira",
        match_count: 2,
        current_raw_prose: "Ozone hung in the ozone room.",
        proposed_raw_prose: "Brine hung in the brine room.",
        snippets: [
          {
            before_prefix: "",
            before_match: "Ozone",
            before_suffix: " hung in the…",
            after_match: "Brine",
          },
        ],
        would_become_empty: false,
        shared_branch_warning: "Shared with 2 branches — this edit updates all of them.",
        already_edited: true,
      },
      {
        turn_id: "t_3",
        depth_index: 3,
        actor_name: "Kira",
        match_count: 1,
        current_raw_prose: "ozone",
        proposed_raw_prose: "",
        snippets: [
          { before_prefix: "", before_match: "ozone", before_suffix: "", after_match: "" },
        ],
        would_become_empty: true,
        already_edited: false,
      },
    ],
  };

  it("unchecks would_become_empty turns and applies inline overrides verbatim", () => {
    const checked = buildCheckedPreviewTurnIds(samplePreview);
    expect(Array.from(checked)).toEqual(["t_2"]);
    expect(countSelectedMatches(samplePreview, checked)).toEqual({
      selectedTurns: 1,
      selectedMatches: 2,
    });
    const edits = buildApplyEditsPayload(samplePreview, checked, {
      t_2: "Custom cedar text.",
    });
    expect(edits).toEqual([
      {
        turn_id: "t_2",
        expected_current_prose: "Ozone hung in the ozone room.",
        new_prose: "Custom cedar text.",
      },
    ]);

    // Clearing an inline override to empty excludes that turn from counts & apply payload
    expect(countSelectedMatches(samplePreview, checked, { t_2: "   " })).toEqual({
      selectedTurns: 0,
      selectedMatches: 0,
    });
    expect(buildApplyEditsPayload(samplePreview, checked, { t_2: "   " })).toEqual([]);
  });

  it("renders ProseReplacePanel and Replace… buttons inside ContextHealthProseTab", () => {
    const diagnostics: ProseDiagnosticsResponse = {
      campaign_id: "camp_1",
      leaf_turn_id: "t_3",
      window_requested: 20,
      analyzed_turn_count: 5,
      total_words: 300,
      total_sentences: 20,
      lexical_diversity_mattr: 0.72,
      overall_status: "elevated",
      repeated_phrases: [
        {
          phrase: "neon rain",
          ngram_size: 2,
          count: 4,
          turn_count: 3,
          turn_depths: [1, 2, 3],
          sample_snippet: "Neon rain slicked the glass.",
          severity: "medium",
          hint_text: "Vary weather imagery.",
        },
      ],
      mannerism_hits: [
        {
          family_id: "breath_exhale",
          family_label: "Breath & Sigh Tics",
          matched_variants: ["let out a breath"],
          count: 3,
          turn_count: 3,
          turn_depths: [1, 2, 3],
          speaker_names: ["Kira"],
          severity: "high",
          hint_text: "Show tension through posture instead of sighs.",
        },
      ],
      sentence_openers: [
        {
          opener: "she felt",
          count: 5,
          turn_count: 3,
          share_pct: 25,
          turn_depths: [1, 2, 3],
          severity: "medium",
          hint_text: "Lead with concrete action or sensory detail.",
        },
      ],
      corrective_hints: [],
    };
    const html = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        leafTurnId="t_3"
        initialDiagnostics={diagnostics}
      />,
    );
    expect(html).toContain("data-prose-replace-panel=\"true\"");
    expect(html.split(">Replace…<").length - 1).toBe(3);
  });

  it("renders preview skip counts, badges, variant chips, and undo banner", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <ProseReplacePanel
        campaignId="camp_1"
        leafTurnId="t_3"
        initialOpen
        initialPreview={samplePreview}
        prefill={{
          searchText: "let out a breath",
          variants: ["let out a breath", "exhaled a slow breath"],
          nonce: 1,
        }}
        proseReplace={{
          lastUndoSnapshot: [
            { turn_id: "t_2", previous_raw_prose: "Old", previous_original_raw_prose: null },
          ],
          isUndoing: false,
          undoError: null,
          onApply: vi.fn(),
          onUndoLast: vi.fn(),
        }}
      />,
    );
    expect(html).toContain("7 skipped in closed chapters");
    expect(html).toContain("Would be empty");
    expect(html).toContain("Shared branch");
    expect(html).toContain("exhaled a slow breath");
    expect(html).toContain("Undo last replace");
    expect(html).toContain("Apply (1 turn)");
  });
});
