import ReactDOMServer from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { streamPovReplay } from "../../api";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  CampaignTurnDelta,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  PersonaRecord,
  PovCandidatesResponse,
  TurnNodeRecord,
  TurnPovViewRecord,
} from "../../types";
import {
  computePovFeedProjection,
  countUncachedWitnessedTurns,
  resolveChapterPovBadges,
  resolveEffectiveTurnPovDisplay,
} from "../../utils/povFeedHelpers";
import { applyPhase5TurnDelta } from "../../utils/turnDelta";
import { ChapterCard } from "../chat/ChapterCard";
import { TurnCard } from "../chat/TurnCard";
import { ViewpointSwitchDrawer } from "../chat/ViewpointSwitchDrawer";
import type { PovReplayController } from "../chat/hooks/usePovReplayState";
import {
  PovCutBannerAndArchive,
  PovReplayProgressBanner,
} from "../chat/pov/PovCutFeedElements";

function makeChar(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: "char_viktor",
    name: "Viktor Vance",
    tagline: "Dockside fixer",
    character_bio: "Runs Pier 4.",
    physical_appearance: "Weathered coat",
    species: "Human",
    sex: "Male",
    pronouns: "he/him",
    age: "42",
    core_persona: "Calm and calculating.",
    initial_message: "Speak fast.",
    creator: "test",
    creator_notes: "",
    tags: [],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0.1,
      arousal: 0.3,
      core_drive: "Stay ahead",
      core_fear: "Exposure",
      default_want: "Read the room",
      default_plan: "- Stay guarded",
    },
    memory_shards: [],
    version: 1,
    portraits: {},
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeState(
  characterId: string,
  locId: string,
  overrides: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: characterId,
    current_location_id: locId,
    mood_label: "Calm",
    valence: 0,
    arousal: 0.3,
    active_want: "watch",
    active_plan: "wait",
    relationship_notes: {},
    inventory: [],
    ...overrides,
  };
}

function makeTurn(overrides: Partial<TurnNodeRecord> = {}): TurnNodeRecord {
  return {
    id: "t1",
    campaign_id: "camp_1",
    parent_turn_id: "t0",
    depth_index: 1,
    user_message: "I slide the manifest across the bar.",
    actor_id: "char_viktor",
    pov_actor_id: "char_persona",
    raw_prose: "CANONICAL VALERIE PROSE AT CANTINA",
    cognition: {
      recall: "",
      feeling: "Focused",
      valence: 0,
      arousal: 0.3,
      want: "Verify cargo",
      plan: "Watch Viktor",
    },
    cognitions: {},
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
        difficulty_class: 12,
        relevant_modifier: 0,
      },
    },
    recalled_items: [],
    world_snapshot: {
      turn_id: "t1",
      world_timestamp: "2094-11-14 20:05",
      campaign_elapsed_minutes: 5,
      active_location_id: "loc_bar",
      scene_flags: [],
    },
    character_states: {
      char_persona: makeState("char_persona", "loc_bar"),
      char_viktor: makeState("char_viktor", "loc_bar"),
    },
    created_at: "2026-01-01T00:05:00Z",
    ...overrides,
  };
}

const LOC_BAR: LocationNode = {
  id: "loc_bar",
  world_id: "w1",
  name: "Cantina Bar",
  summary: "",
  description: "",
  environmental_tags: [],
  is_starting_location: true,
};

const PERSONA: PersonaRecord = {
  id: "pers_1",
  owner_id: "owner_1",
  name: "Valerie Wells",
  species: "Human",
  age_is_secret: false,
  equipped: [],
  inventory: [],
  lore_entries: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function makePovView(
  turnId: string,
  overrides: Partial<TurnPovViewRecord> = {}
): TurnPovViewRecord {
  return {
    turn_id: turnId,
    viewer_actor_id: "char_viktor",
    witness_mode: "witnessed",
    pov_prose: "REWRITTEN VIKTOR PROSE AT CANTINA",
    pov_action_summary: "Valerie slid the manifest across the bar while you watched.",
    source_hash: "abc123",
    prompt_version: 1,
    model_name: "test-model",
    created_at: "2026-01-01T00:10:00Z",
    ...overrides,
  };
}

function makeBundle(overrides: Partial<CampaignStateBundle> = {}): CampaignStateBundle {
  const personaChar = makeChar({ id: "char_persona", name: "Valerie Wells" });
  const viktor = makeChar({ id: "char_viktor", name: "Viktor Vance" });
  const t0 = makeTurn({
    id: "t0",
    parent_turn_id: null,
    depth_index: 0,
    user_message: "",
    pov_actor_id: "char_persona",
    raw_prose: "Root opening scene.",
  });
  const t1 = makeTurn({ id: "t1", parent_turn_id: "t0", depth_index: 1 });
  const t2 = makeTurn({
    id: "t2",
    parent_turn_id: "t1",
    depth_index: 2,
    user_message: "Valerie leans close to inspect the crate.",
    raw_prose: "CANONICAL UNREWRITTEN EARLIER PROSE",
  });
  const t3 = makeTurn({
    id: "t3",
    parent_turn_id: "t2",
    depth_index: 3,
    pov_actor_id: "char_viktor",
    user_message: "I pocket the manifest.",
    raw_prose: "NATIVE VIKTOR TURN PROSE",
  });
  const base: CampaignStateBundle = {
    campaign: {
      id: "camp_1",
      world_id: "w1",
      character_id: "char_viktor",
      persona_id: "pers_1",
      persona_character_id: "char_persona",
      active_pov_actor_id: "char_viktor",
      pov_replay_mode: "replay",
      pov_cut_anchor_turn_id: "t2",
      persona_snapshot: PERSONA,
      name: "Test",
      active_leaf_turn_id: "t3",
      world_settings: { describe_on_first_visit: false, unlock_lore: false },
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [t0, t1, t2, t3],
    all_turn_nodes: [t0, t1, t2, t3],
    current_world_snapshot: t3.world_snapshot,
    current_character_state: makeState("char_viktor", "loc_bar"),
    character_states: {
      char_persona: makeState("char_persona", "loc_bar"),
      char_viktor: makeState("char_viktor", "loc_bar"),
    },
    character_records: {
      char_persona: personaChar,
      char_viktor: viktor,
    },
    present_character_ids: ["char_persona", "char_viktor"],
    active_location: LOC_BAR,
    neighbor_locations: [],
    visible_locations: [LOC_BAR],
    episodic_chunks: [],
    pov_views_by_turn_id: {
      t1: makePovView("t1"),
    },
  };
  return {
    ...base,
    ...overrides,
  };
}

function makeReplayController(
  overrides: Partial<PovReplayController> = {}
): PovReplayController {
  return {
    status: "idle",
    scope: "recent_window",
    completed: 0,
    total: 0,
    currentTurnDepth: null,
    error: null,
    isUpdatingMode: false,
    startReplay: vi.fn(async () => {}),
    pauseReplay: vi.fn(),
    resumeReplay: vi.fn(async () => {}),
    switchToPovCut: vi.fn(async () => {}),
    switchToReplayNow: vi.fn(async () => {}),
    dismissReplayBanner: vi.fn(),
    ...overrides,
  };
}

describe("POV Turn Replay Rewriter & Multi-POV Chapters UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("streams POV replay SSE events (start, turn_committed, complete, error) cleanly", async () => {
    const view = makePovView("t1");
    const sseBody = [
      `event: start\ndata: ${JSON.stringify({ viewer_actor_id: "char_viktor", scope: "recent_window", total: 1, turn_ids: ["t1"] })}\n\n`,
      `event: turn_committed\ndata: ${JSON.stringify({ completed: 1, total: 1, turn_id: "t1", depth_index: 1, view })}\n\n`,
      `event: complete\ndata: ${JSON.stringify({ viewer_actor_id: "char_viktor", scope: "recent_window", completed: 1, total: 1 })}\n\n`,
    ].join("");

    const encoder = new TextEncoder();
    const mockFetch = vi.fn(async () => {
      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode(sseBody));
          controller.close();
        },
      });
      return new Response(stream, { status: 200 });
    });
    vi.stubGlobal("fetch", mockFetch);

    const onStart = vi.fn();
    const onTurnCommitted = vi.fn();
    const onComplete = vi.fn();

    await streamPovReplay(
      "camp_1",
      { scope: "recent_window", recent_limit: 20 },
      { onStart, onTurnCommitted, onComplete }
    );

    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [reqUrl, reqInit] = mockFetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(reqUrl).toContain("/campaigns/camp_1/pov/replay/stream");
    expect(reqInit.method).toBe("POST");
    expect(onStart).toHaveBeenCalledWith(
      expect.objectContaining({ total: 1, turn_ids: ["t1"] })
    );
    expect(onTurnCommitted).toHaveBeenCalledWith(
      expect.objectContaining({ turn_id: "t1", completed: 1, view })
    );
    expect(onComplete).toHaveBeenCalledWith(
      expect.objectContaining({ completed: 1, total: 1 })
    );
  });

  it("projects rewritten POV prose and action summaries in Replay mode while preserving GM & native turns", () => {
    const bundle = makeBundle();
    const t1 = bundle.active_branch_turns[1];
    const t2 = bundle.active_branch_turns[2];
    const t3 = bundle.active_branch_turns[3];

    const rewrittenPlayer = resolveEffectiveTurnPovDisplay({
      turn: t1,
      bundle,
      gmUnlockLore: false,
      allCharacters: Object.values(bundle.character_records ?? {}),
    });
    expect(rewrittenPlayer.isRewrittenView).toBe(true);
    expect(rewrittenPlayer.displayProse).toBe("REWRITTEN VIKTOR PROSE AT CANTINA");
    expect(rewrittenPlayer.displayUserMessage).toContain("Valerie slid the manifest");

    const unrewrittenPlayer = resolveEffectiveTurnPovDisplay({
      turn: t2,
      bundle,
      gmUnlockLore: false,
    });
    expect(unrewrittenPlayer.isRewrittenView).toBe(false);
    expect(unrewrittenPlayer.displayProse).toBe("CANONICAL UNREWRITTEN EARLIER PROSE");
    expect(countUncachedWitnessedTurns(bundle, false)).toBe(1);

    const nativeTurn = resolveEffectiveTurnPovDisplay({
      turn: t3,
      bundle: {
        ...bundle,
        pov_views_by_turn_id: {
          ...bundle.pov_views_by_turn_id,
          t3: makePovView("t3", { pov_prose: "SHOULD NOT OVERRIDE NATIVE" }),
        },
      },
      gmUnlockLore: false,
    });
    expect(nativeTurn.witnessMode).toBe("native");
    expect(nativeTurn.isRewrittenView).toBe(false);
    expect(nativeTurn.displayProse).toBe("NATIVE VIKTOR TURN PROSE");

    const gmView = resolveEffectiveTurnPovDisplay({
      turn: t1,
      bundle,
      gmUnlockLore: true,
    });
    expect(gmView.isRewrittenView).toBe(false);
    expect(gmView.displayProse).toBe("CANONICAL VALERIE PROSE AT CANTINA");

    const cutBundle = makeBundle({
      campaign: { ...bundle.campaign, pov_replay_mode: "cut" },
    });
    const cutView = resolveEffectiveTurnPovDisplay({
      turn: t1,
      bundle: cutBundle,
      gmUnlockLore: false,
    });
    expect(cutView.isRewrittenView).toBe(false);
    expect(cutView.hasCachedPovView).toBe(true);
  });

  it("renders TurnCard with rewritten POV prose vs un-rewritten fallback vs GM Mode unlock", () => {
    const bundle = makeBundle();
    const t1 = bundle.active_branch_turns[1];
    const t2 = bundle.active_branch_turns[2];
    const viktor = bundle.character_records!.char_viktor;
    const allChars = Object.values(bundle.character_records ?? {});

    const sharedProps = {
      turnIdx: 1,
      character: viktor,
      allCampaignCharacters: allChars,
      presentCharacterIds: ["char_persona", "char_viktor"],
      siblings: [],
      isBusy: false,
      isDeletingTurn: false,
      isEditingThisTurn: false,
      hasActiveEditingTurn: false,
      hasDeleteLastHandler: false,
      cogOpen: false,
      memOpen: false,
      phase4ProgressByTurn: {},
      onToggleCognition: vi.fn(),
      onToggleMemories: vi.fn(),
      onCheckoutTurn: vi.fn(),
      onStartEdit: vi.fn(),
      onCancelEdit: vi.fn(),
      onSwipeRegenerate: vi.fn(),
      onDeleteLast: vi.fn(),
      onOpenAgentModal: vi.fn(),
    };

    const rewrittenHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnCard {...sharedProps} turn={t1} bundle={bundle} />
    );
    expect(rewrittenHtml).toContain("REWRITTEN VIKTOR PROSE AT CANTINA");
    expect(rewrittenHtml).toContain("Valerie slid the manifest across the bar while you watched.");
    expect(rewrittenHtml).toContain("POV Replay · Viktor Vance");
    expect(rewrittenHtml).not.toContain("CANONICAL VALERIE PROSE AT CANTINA");

    const unrewrittenHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnCard {...sharedProps} turn={t2} bundle={bundle} />
    );
    expect(unrewrittenHtml).toContain("CANONICAL UNREWRITTEN EARLIER PROSE");
    expect(unrewrittenHtml).toContain("Viewed as Valerie Wells");
    expect(unrewrittenHtml).toContain("Original POV prose (not yet rewritten)");

    const gmBundle = makeBundle({
      campaign: {
        ...bundle.campaign,
        world_settings: { describe_on_first_visit: false, unlock_lore: true },
      },
    });
    const gmHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnCard {...sharedProps} turn={t1} bundle={gmBundle} />
    );
    expect(gmHtml).toContain("CANONICAL VALERIE PROSE AT CANTINA");
    expect(gmHtml).not.toContain("POV Replay · Viktor Vance");
  });

  it("renders mirrored SSE replay progress, Pause/Resume/Switch to POV Cut, Rewrite POV now, and Rewrite earlier turns", () => {
    const bundle = makeBundle();
    const projection = computePovFeedProjection({
      bundle,
      allCharacters: Object.values(bundle.character_records ?? {}),
      gmUnlockLore: false,
    });

    const streamingReplay = makeReplayController({
      status: "streaming",
      completed: 2,
      total: 5,
      currentTurnDepth: 4,
    });

    const feedStreamingHtml = ReactDOMServer.renderToStaticMarkup(
      <PovCutBannerAndArchive
        projection={projection}
        replay={streamingReplay}
        unrewrittenWitnessedCount={1}
        hasMoreUncachedHistory={false}
        gmUnlockLore={false}
        renderArchivedTurn={() => null}
      />
    );
    expect(feedStreamingHtml).toContain("Rewriting witnessed turns 2/5");
    expect(feedStreamingHtml).toContain("Turn #4");
    expect(feedStreamingHtml).toContain("Pause");
    expect(feedStreamingHtml).toContain("Switch to POV Cut");

    const candidatesData: PovCandidatesResponse = {
      active_pov_actor_id: "char_viktor",
      outgoing_actor_id: "char_viktor",
      outgoing_actor_name: "Viktor Vance",
      outgoing_is_persona: false,
      outgoing_persona_has_minimum_profile: true,
      pov_replay_mode: "replay",
      candidates: [
        {
          actor_id: "char_persona",
          name: "Valerie Wells",
          tagline: "Courier",
          character_scope: "campaign_persona",
          current_location_id: "loc_bar",
          current_location_name: "Cantina Bar",
          is_current_pov: false,
          is_in_transit: false,
          autonomy_stance: "autonomous",
        },
      ],
    };

    const drawerStreamingHtml = ReactDOMServer.renderToStaticMarkup(
      <ViewpointSwitchDrawer
        isCampaignBusy={false}
        povState={{
          isOpen: true,
          isClosing: false,
          open: vi.fn(),
          close: vi.fn(),
          toggle: vi.fn(),
          candidatesData,
          isLoadingCandidates: false,
          candidatesError: null,
          reloadCandidates: vi.fn(async () => {}),
          selectedTargetActorId: "char_persona",
          setSelectedTargetActorId: vi.fn(),
          handoverDraft: null,
          setHandoverDraft: vi.fn(),
          handoverCached: false,
          isSynthesizing: false,
          synthesisError: null,
          refreshSynthesis: vi.fn(async () => {}),
          handoverNote: "",
          setHandoverNote: vi.fn(),
          isRefiningHandover: false,
          refineError: null,
          handleRefineHandover: vi.fn(async () => {}),
          replayMode: "replay",
          setReplayMode: vi.fn(),
          inlineProfile: null,
          setInlineProfile: vi.fn(),
          inlineProfileNote: "",
          setInlineProfileNote: vi.fn(),
          saveToMaster: false,
          setSaveToMaster: vi.fn(),
          isDraftingProfile: false,
          isSavingProfile: false,
          profileError: null,
          handleDraftInlineProfile: vi.fn(async () => {}),
          handleSaveInlineProfile: vi.fn(async () => {}),
          handleToggleAutonomyStance: vi.fn(),
          isSwitching: false,
          switchError: null,
          handleConfirmSwitch: vi.fn(async () => {}),
          replay: streamingReplay,
        }}
      />
    );
    expect(drawerStreamingHtml).toContain("Rewriting witnessed turns 2/5");
    expect(drawerStreamingHtml).toContain("Pause");
    expect(drawerStreamingHtml).toContain("Switch to POV Cut");

    const pausedHtml = ReactDOMServer.renderToStaticMarkup(
      <PovReplayProgressBanner
        replay={makeReplayController({
          status: "paused",
          completed: 2,
          total: 5,
        })}
        activePovName="Viktor Vance"
      />
    );
    expect(pausedHtml).toContain("POV rewrite paused (2/5 saved for Viktor Vance)");
    expect(pausedHtml).toContain("Resume");
    expect(pausedHtml).toContain("Switch to POV Cut");

    const backfillHtml = ReactDOMServer.renderToStaticMarkup(
      <PovCutBannerAndArchive
        projection={projection}
        replay={makeReplayController({ status: "idle" })}
        unrewrittenWitnessedCount={1}
        hasMoreUncachedHistory={false}
        gmUnlockLore={false}
        renderArchivedTurn={() => null}
      />
    );
    expect(backfillHtml).toContain("Rewrite earlier turns");
    expect(backfillHtml).toContain("Switch to POV Cut");

    const cutBundle = makeBundle({
      campaign: { ...bundle.campaign, pov_replay_mode: "cut" },
    });
    const cutProjection = computePovFeedProjection({
      bundle: cutBundle,
      allCharacters: Object.values(cutBundle.character_records ?? {}),
      gmUnlockLore: false,
    });
    const cutHtml = ReactDOMServer.renderToStaticMarkup(
      <PovCutBannerAndArchive
        projection={cutProjection}
        replay={makeReplayController({ status: "idle" })}
        gmUnlockLore={false}
        renderArchivedTurn={() => <div />}
      />
    );
    expect(cutHtml).toContain("Rewrite POV now");
  });

  it("derives Multi-POV badges on chapters and merges pov_views_by_turn_id on Phase 5 deltas", () => {
    const bundle = makeBundle();
    const chapter: CampaignChapterRecord = {
      id: "chap_1",
      campaign_id: "camp_1",
      start_turn_id: "t1",
      end_turn_id: "t3",
      title: "Crossroads",
      summary: "Two perspectives converge at the cantina.",
      novel_prose: "",
      status: "ready",
      user_edited: false,
      pov_mode: "third_person",
      length_preset: "standard",
      steering_note: "",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      chapter_number: 1,
      start_turn_depth: 1,
      end_turn_depth: 3,
      turn_count: 3,
      is_latest_on_branch: true,
    };

    const povBadges = resolveChapterPovBadges({
      chapter,
      bundle,
      allCharacters: Object.values(bundle.character_records ?? {}),
    });
    expect(povBadges.map((b) => b.label)).toEqual(["Valerie Wells", "Viktor Vance"]);

    const chapterHtml = ReactDOMServer.renderToStaticMarkup(
      <ChapterCard
        chapter={chapter}
        povBadges={povBadges}
        isExpanded={false}
        onToggleExpand={vi.fn()}
        onOpenInStory={vi.fn()}
      />
    );
    expect(chapterHtml).toContain("Multi-POV (2)");
    expect(chapterHtml).toContain("Valerie Wells");
    expect(chapterHtml).toContain("Viktor Vance");

    const deltaTurn = makeTurn({ id: "t4", parent_turn_id: "t3", depth_index: 4 });
    const delta: CampaignTurnDelta = {
      campaign: bundle.campaign,
      turn: deltaTurn,
      current_world_snapshot: deltaTurn.world_snapshot,
      current_character_state: bundle.current_character_state,
      character_states: bundle.character_states,
      character_records: bundle.character_records,
      present_character_ids: bundle.present_character_ids,
      active_location: bundle.active_location,
      neighbor_locations: bundle.neighbor_locations,
      visible_locations: bundle.visible_locations,
      episodic_chunks: [],
      pov_views_by_turn_id: {
        t4: makePovView("t4"),
      },
    };
    const merged = applyPhase5TurnDelta(bundle, delta);
    expect(merged?.pov_views_by_turn_id?.t1).toBeTruthy();
    expect(merged?.pov_views_by_turn_id?.t4?.pov_prose).toBe(
      "REWRITTEN VIKTOR PROSE AT CANTINA"
    );
  });
});
