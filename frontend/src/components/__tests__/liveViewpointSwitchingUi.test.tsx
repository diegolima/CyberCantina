import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  PersonaRecord,
  PovCandidatesResponse,
  PovHandoverDraft,
  TurnNodeRecord,
} from "../../types";
import {
  buildOffscreenDigestForSpan,
  classifyTurnWitnessMode,
  computePovFeedProjection,
  resolvePovActorBadge,
} from "../../utils/povFeedHelpers";
import { BranchGraphCanvas } from "../story/BranchGraphCanvas";
import { ViewpointSwitchDrawer } from "../chat/ViewpointSwitchDrawer";
import { PovAutonomousQuickSetupCard } from "../chat/pov/PovAutonomousQuickSetupCard";
import {
  PovCutArchiveShell,
  PovOffscreenDigestCard,
  PovPausedTransitNotice,
  PovSwitchDivider,
} from "../chat/pov/PovCutFeedElements";
import { PovHandoverCard } from "../chat/pov/PovHandoverCard";
import povHandoverCardSource from "../chat/pov/PovHandoverCard.tsx?raw";
import { ChatStageHeader } from "../chat/stage/ChatStageHeader";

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
    user_message: "I check the ledger.",
    actor_id: "char_mara",
    pov_actor_id: "char_persona",
    raw_prose: "SECRET PROSE SHOULD NOT LEAK",
    cognition: {
      recall: "",
      feeling: "Neutral",
      valence: 0,
      arousal: 0.3,
      want: "Check ledger",
      plan: "Scan pages",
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
    character_states: {},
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

const LOC_DOCKS: LocationNode = {
  id: "loc_docks",
  world_id: "w1",
  name: "Cargo Docks",
  summary: "",
  description: "",
  environmental_tags: [],
  is_starting_location: false,
};

const PERSONA: PersonaRecord = {
  id: "pers_1",
  owner_id: "owner_1",
  name: "Valerie Wells",
  species: "Human",
  age_is_secret: true,
  equipped: [],
  inventory: [],
  lore_entries: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

describe("Live viewpoint switching, POV Cut & Branch Graph UI", () => {
  it("classifies native/witnessed/unwitnessed turns and collapses unwitnessed spans into non-spoiler digests", () => {
    const t0 = makeTurn({
      id: "t0",
      parent_turn_id: null,
      depth_index: 0,
      pov_actor_id: "char_persona",
      world_snapshot: {
        turn_id: "t0",
        world_timestamp: "2094-11-14 20:00",
        campaign_elapsed_minutes: 0,
        active_location_id: "loc_bar",
        scene_flags: [],
      },
    });
    const t1 = makeTurn({
      id: "t1",
      parent_turn_id: "t0",
      depth_index: 1,
      pov_actor_id: "char_persona",
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_bar"),
      },
    });
    const t2 = makeTurn({
      id: "t2",
      parent_turn_id: "t1",
      depth_index: 2,
      pov_actor_id: "char_persona",
      user_message: "SECRET USER PROMPT SHOULD NOT LEAK",
      raw_prose: "CONFIDENTIAL PERSONA SECRET AT BAR",
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_docks"),
      },
      world_snapshot: {
        turn_id: "t2",
        world_timestamp: "2094-11-14 20:15",
        campaign_elapsed_minutes: 15,
        active_location_id: "loc_bar",
        scene_flags: [],
      },
      post_turn: {
        elapsed_minutes: 10,
        transition_type: "stay",
        scene_flags_updated: [],
        party_event_delta: {
          invite_outcomes: [],
          formed_party_ids: [],
          updated_party_ids: [],
          disbanded_party_ids: [],
          departed_member_ids: [],
          stayed_behind_ids: [],
          followed_player_ids: [],
          notes: [],
          movement_events: [
            {
              unit_kind: "solo",
              unit_id: "char_viktor",
              unit_name: "Viktor Vance",
              character_id: "char_viktor",
              kind: "arrived_destination",
              from_location_id: "loc_bar",
              to_location_id: "loc_docks",
            },
            {
              unit_kind: "solo",
              unit_id: "char_mara",
              unit_name: "Mara Chen",
              character_id: "char_mara",
              kind: "arrived_destination",
              from_location_id: "loc_bar",
              to_location_id: "loc_vault_secret",
            },
          ],
        },
      },
    });
    const t3 = makeTurn({
      id: "t3",
      parent_turn_id: "t2",
      depth_index: 3,
      pov_actor_id: "char_persona",
      raw_prose: "ANOTHER CONFIDENTIAL SCENE",
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_docks"),
      },
      world_snapshot: {
        turn_id: "t3",
        world_timestamp: "2094-11-14 20:25",
        campaign_elapsed_minutes: 25,
        active_location_id: "loc_bar",
        scene_flags: [],
      },
    });
    const t4 = makeTurn({
      id: "t4",
      parent_turn_id: "t3",
      depth_index: 4,
      pov_actor_id: "char_viktor",
      user_message: "I inspect the cargo manifest.",
      raw_prose: "Viktor checks the seals.",
      world_snapshot: {
        turn_id: "t4",
        world_timestamp: "2094-11-14 20:30",
        campaign_elapsed_minutes: 30,
        active_location_id: "loc_docks",
        scene_flags: [],
      },
    });

    expect(classifyTurnWitnessMode(t1, "char_viktor")).toBe("witnessed");
    expect(classifyTurnWitnessMode(t2, "char_viktor")).toBe("unwitnessed");
    expect(classifyTurnWitnessMode(t4, "char_viktor")).toBe("native");

    // In-transit actor at active_location_id is unwitnessed unless acting/targeted
    const inTransitTurn = makeTurn({
      id: "t_transit",
      depth_index: 2,
      pov_actor_id: "char_persona",
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_bar", {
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
            leg_elapsed_minutes: 3,
            dwell_remaining_minutes: 0,
            in_transit: true,
          },
        }),
      },
    });
    expect(classifyTurnWitnessMode(inTransitTurn, "char_viktor")).toBe("unwitnessed");

    // join_meta.entry_mode === "arrived" treats depth_index <= joined_at_depth as unwitnessed
    const arrivedAtJoinTurn = makeTurn({
      id: "t_join",
      depth_index: 2,
      pov_actor_id: "char_persona",
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_bar", {
          join_meta: {
            joined_at_turn_id: "t_join",
            joined_at_depth: 2,
            join_location_id: "loc_bar",
            entry_mode: "arrived",
          },
        }),
      },
    });
    expect(classifyTurnWitnessMode(arrivedAtJoinTurn, "char_viktor")).toBe("unwitnessed");
    expect(
      classifyTurnWitnessMode({ ...arrivedAtJoinTurn, depth_index: 3 }, "char_viktor")
    ).toBe("witnessed");

    // Party movement events without character_id are surfaced when viewer is in the party
    const partyMoveTurn = makeTurn({
      id: "t_party",
      depth_index: 2,
      pov_actor_id: "char_persona",
      world_snapshot: {
        turn_id: "t_party",
        world_timestamp: "2094-11-14 20:15",
        campaign_elapsed_minutes: 15,
        active_location_id: "loc_bar",
        scene_flags: [],
        parties: [
          {
            id: "party_docks",
            name: "Dock Crew",
            member_ids: ["char_viktor", "char_mara"],
            leader_id: "char_viktor",
            location_id: "loc_docks",
          },
        ],
      },
      character_states: {
        char_persona: makeState("char_persona", "loc_bar"),
        char_viktor: makeState("char_viktor", "loc_docks"),
      },
      post_turn: {
        elapsed_minutes: 10,
        transition_type: "stay",
        scene_flags_updated: [],
        party_event_delta: {
          invite_outcomes: [],
          formed_party_ids: [],
          updated_party_ids: [],
          disbanded_party_ids: [],
          departed_member_ids: [],
          stayed_behind_ids: [],
          followed_player_ids: [],
          notes: [],
          movement_events: [
            {
              unit_kind: "party",
              unit_id: "party_docks",
              party_id: "party_docks",
              unit_name: "Dock Crew",
              character_id: null,
              kind: "arrived_destination",
              from_location_id: "loc_bar",
              to_location_id: "loc_docks",
            },
          ],
        },
      },
    });
    const partyDigest = buildOffscreenDigestForSpan([partyMoveTurn], "char_viktor", {
      loc_bar: "Cantina Bar",
      loc_docks: "Cargo Docks",
    });
    expect(partyDigest.movementHighlights).toEqual([
      "Dock Crew: Arrived at Cargo Docks.",
    ]);

    const digest = buildOffscreenDigestForSpan([t2, t3], "char_viktor", {
      loc_bar: "Cantina Bar",
      loc_docks: "Cargo Docks",
    });
    expect(digest.turnCount).toBe(2);
    expect(digest.elapsedMinutes).toBe(10);
    expect(digest.locationsVisited).toEqual(["Cargo Docks"]);
    expect(digest.movementHighlights).toEqual(["Arrived at Cargo Docks."]);
    const digestJson = JSON.stringify(digest);
    expect(digestJson).not.toContain("CONFIDENTIAL PERSONA SECRET");
    expect(digestJson).not.toContain("ANOTHER CONFIDENTIAL SCENE");
    expect(digestJson).not.toContain("SECRET USER PROMPT SHOULD NOT LEAK");
    expect(digestJson).not.toContain("loc_vault_secret");
    expect(digestJson).not.toContain("Mara Chen");
    const digestCardHtml = ReactDOMServer.renderToStaticMarkup(
      <PovOffscreenDigestCard digest={digest} activePovName="Viktor Vance" />
    );
    expect(digestCardHtml).not.toContain("CONFIDENTIAL PERSONA SECRET");
    expect(digestCardHtml).not.toContain("SECRET USER PROMPT SHOULD NOT LEAK");
    expect(digestCardHtml).not.toContain("loc_vault_secret");
    expect(digestCardHtml).not.toContain("Mara Chen");

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Ensemble",
        world_id: "w1",
        character_id: "char_viktor",
        persona_id: "pers_1",
        persona_character_id: "char_persona",
        active_pov_actor_id: "char_viktor",
        pov_replay_mode: "cut",
        pov_cut_anchor_turn_id: "t3",
        persona_snapshot: PERSONA,
        created_at: "",
      },
      active_branch_turns: [t0, t1, t2, t3, t4],
      all_turn_nodes: [t0, t1, t2, t3, t4],
      current_world_snapshot: t4.world_snapshot,
      current_character_state: null,
      character_records: {
        char_persona: makeChar({
          id: "char_persona",
          name: "Valerie Wells",
          character_scope: "campaign_persona",
        }),
        char_viktor: makeChar({ id: "char_viktor", name: "Viktor Vance" }),
      },
      active_location: LOC_DOCKS,
      neighbor_locations: [],
      visible_locations: [LOC_BAR, LOC_DOCKS],
      episodic_chunks: [],
    };

    const playerProj = computePovFeedProjection({
      bundle,
      gmUnlockLore: false,
    });
    expect(playerProj.isPovCutActive).toBe(true);
    expect(playerProj.archivedTurnIds.has("t3")).toBe(true);
    expect(playerProj.archivedTurnIds.has("t4")).toBe(false);
    expect(playerProj.archiveOriginalPovLabels).toEqual(["Valerie Wells"]);
    expect(playerProj.archiveEntries.map((e) => e.kind)).toEqual([
      "turn",
      "turn",
      "digest",
    ]);

    const gmProj = computePovFeedProjection({
      bundle,
      gmUnlockLore: true,
    });
    expect(gmProj.isPovCutActive).toBe(false);
    expect(gmProj.archivedTurnIds.size).toBe(0);
    expect(gmProj.suppressedUnwitnessedTurnIds.size).toBe(0);
  });

  it("renders ViewpointSwitchDrawer with candidate cast, inline Autonomous setup, and consolidated handover card", () => {
    const candidatesData: PovCandidatesResponse = {
      active_pov_actor_id: "char_persona",
      outgoing_actor_id: "char_persona",
      outgoing_actor_name: "Valerie Wells",
      outgoing_is_persona: true,
      outgoing_persona_has_minimum_profile: false,
      outgoing_persona_profile: null,
      active_leaf_turn_id: "t3",
      pov_replay_mode: "cut",
      candidates: [
        {
          actor_id: "char_persona",
          name: "Valerie Wells",
          tagline: "Courier",
          character_scope: "campaign_persona",
          current_location_id: "loc_bar",
          current_location_name: "Cantina Bar",
          is_current_pov: true,
          is_in_transit: false,
          autonomy_stance: "autonomous",
        },
        {
          actor_id: "char_mara",
          name: "Viktor Vance",
          tagline: "Fixer",
          character_scope: "library",
          current_location_id: "loc_docks",
          current_location_name: "Cargo Docks",
          is_current_pov: false,
          is_in_transit: true,
          party_id: "party_docks",
          party_name: "Dock Crew",
          autonomy_stance: "cautious",
        },
      ],
    };

    const draft: PovHandoverDraft = {
      mood_label: "Alert",
      valence: -0.1,
      arousal: 0.6,
      active_want: "Hold the exit",
      active_plan: "- Keep tabs on Viktor",
      bonds: [
        {
          target_actor_id: "char_viktor",
          target_name: "Viktor Vance",
          warmth: 0.1,
          trust: 0.3,
          respect: 0.5,
          grievance: 0,
          obligation: 0,
          relationship_note: "Reluctant ally at the docks.",
        },
      ],
      autonomy_stance: "cautious",
    };

    const drawerMissingProfileHtml = ReactDOMServer.renderToStaticMarkup(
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
          selectedTargetActorId: "char_viktor",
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
          replayMode: "cut",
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
        }}
      />
    );
    expect(drawerMissingProfileHtml).toContain("Switch Viewpoint");
    expect(drawerMissingProfileHtml).toContain("Viktor Vance");
    expect(drawerMissingProfileHtml).toContain("Cargo Docks");
    expect(drawerMissingProfileHtml).toContain("In Transit");
    expect(drawerMissingProfileHtml).toContain("Dock Crew");
    expect(drawerMissingProfileHtml).toContain("Set Up Autonomous Profile for Valerie Wells");
    expect(drawerMissingProfileHtml).toContain("1-Click AI Draft");
    expect(drawerMissingProfileHtml).not.toContain("Confirm Switch");
    expect(drawerMissingProfileHtml).not.toContain("Handover: Valerie Wells");

    const setupMissingDemeanorHtml = ReactDOMServer.renderToStaticMarkup(
      <PovAutonomousQuickSetupCard
        outgoingActorName="Valerie Wells"
        profile={{
          baseline_psyche: makeChar().baseline_psyche,
          core_persona: "",
          communication_style: ["clipped"],
        }}
        onChangeProfile={vi.fn()}
        directorNote=""
        onChangeDirectorNote={vi.fn()}
        saveToMaster={false}
        onChangeSaveToMaster={vi.fn()}
        isDrafting={false}
        isSaving={false}
        error={null}
        onDraftWithAi={vi.fn()}
        onSaveProfile={vi.fn()}
      />
    );
    expect(setupMissingDemeanorHtml).toMatch(
      /<button[^>]*disabled=""[^>]*>.*Save Autonomous Profile &amp; Continue/s
    );

    const setupMissingStyleHtml = ReactDOMServer.renderToStaticMarkup(
      <PovAutonomousQuickSetupCard
        outgoingActorName="Valerie Wells"
        profile={{
          baseline_psyche: makeChar().baseline_psyche,
          core_persona: "Watchful courier.",
          communication_style: [],
        }}
        onChangeProfile={vi.fn()}
        directorNote=""
        onChangeDirectorNote={vi.fn()}
        saveToMaster={false}
        onChangeSaveToMaster={vi.fn()}
        isDrafting={false}
        isSaving={false}
        error={null}
        onDraftWithAi={vi.fn()}
        onSaveProfile={vi.fn()}
      />
    );
    expect(setupMissingStyleHtml).toMatch(
      /<button[^>]*disabled=""[^>]*>.*Save Autonomous Profile &amp; Continue/s
    );

    const setupWithProfileHtml = ReactDOMServer.renderToStaticMarkup(
      <PovAutonomousQuickSetupCard
        outgoingActorName="Valerie Wells"
        profile={{
          baseline_psyche: makeChar().baseline_psyche,
          core_persona: "Watchful courier.",
          communication_style: ["clipped"],
        }}
        onChangeProfile={vi.fn()}
        directorNote=""
        onChangeDirectorNote={vi.fn()}
        saveToMaster
        onChangeSaveToMaster={vi.fn()}
        isDrafting={false}
        isSaving={false}
        error={null}
        onDraftWithAi={vi.fn()}
        onSaveProfile={vi.fn()}
      />
    );
    expect(setupWithProfileHtml).toContain("Also save back to master Persona template");
    expect(setupWithProfileHtml).toContain("Save Autonomous Profile");

    const handoverHtml = ReactDOMServer.renderToStaticMarkup(
      <PovHandoverCard
        outgoingActorName="Valerie Wells"
        targetActorName="Viktor Vance"
        targetInTransit
        draft={draft}
        cachedHit
        isSynthesizing={false}
        synthesisError={null}
        onRefreshSynthesis={vi.fn()}
        onChangeDraft={vi.fn()}
        directorNote=""
        onChangeDirectorNote={vi.fn()}
        isRefining={false}
        refineError={null}
        onRefineWithNote={vi.fn()}
        onToggleAutonomyStance={vi.fn()}
        replayMode="cut"
        onChangeReplayMode={vi.fn()}
        isSwitching={false}
        switchError={null}
        hasTargetSelected
        onSkipAndSwitch={vi.fn()}
        onConfirmSwitch={vi.fn()}
      />
    );
    expect(handoverHtml).toContain("Cached");
    expect(handoverHtml).toContain("Hold Position / Cautious");
    expect(handoverHtml).toContain("POV Cut");
    expect(handoverHtml).toContain("Replay Turns");
    expect(handoverHtml).toContain("Refine with a director note");
    expect(handoverHtml).toContain("Skip / Keep Baseline");
    expect(handoverHtml).toContain("Confirm Switch to Viktor Vance");
    expect(handoverHtml).toContain("In-Transit Pause");
    expect(handoverHtml).not.toContain("Increment #4");
    expect(povHandoverCardSource).not.toContain("Increment #4");
  });

  it("renders ChatStageHeader switch trigger, POV Cut archive elements, and POV-badged Branch Graph", () => {
    const headerHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatStageHeader
        campaignName="Ensemble"
        activeLocationName="Cargo Docks"
        collapsedPresenceLabel="Alone"
        presentCharactersCount={0}
        activeTurnTelemetry={null}
        onOpenTelemetry={vi.fn()}
        showSidebarToggle={false}
        isSidebarOpen={false}
        isInspectorOpen
        hasInspectorAttention={false}
        clockAdvanceFlash={false}
        worldTimestamp="2094-11-14 20:30"
        clockParts={null}
        isBusy={false}
        activeTurnDepth={4}
        activePovName="Viktor Vance"
        isPovDrawerOpen={false}
        onTogglePovDrawer={vi.fn()}
      />
    );
    expect(headerHtml).toContain("Switch Viewpoint (currently Viktor Vance)");

    const cutUiHtml = ReactDOMServer.renderToStaticMarkup(
      <div>
        <PovCutArchiveShell
          archiveOriginalPovLabels={["Valerie Wells"]}
          turnCount={2}
          digestCount={1}
        >
          <div />
        </PovCutArchiveShell>
        <PovSwitchDivider
          activePovName="Viktor Vance"
          archiveLabels={["Valerie Wells"]}
        />
        <PovOffscreenDigestCard
          activePovName="Viktor Vance"
          digest={{
            id: "off1",
            startTurnId: "t2",
            endTurnId: "t3",
            startDepth: 2,
            endDepth: 3,
            turnCount: 2,
            startTimestamp: "20:15",
            endTimestamp: "20:25",
            elapsedMinutes: 10,
            locationsVisited: ["Cargo Docks"],
            movementHighlights: ["Arrived at Cargo Docks."],
          }}
        />
        <PovPausedTransitNotice
          activePovName="Viktor Vance"
          fromLocationName="Cantina Bar"
          currentLocationName="Cargo Docks"
        />
      </div>
    );
    expect(cutUiHtml).toContain("Viewed as Valerie Wells");
    expect(cutUiHtml).toContain("POV Cut · Now viewing as <strong>Viktor Vance</strong>");
    expect(cutUiHtml).toContain("Offscreen Span for Viktor Vance");
    expect(cutUiHtml).toContain("Arrived at Cargo Docks.");
    expect(cutUiHtml).toContain("Paused Journey:");

    const t0 = makeTurn({
      id: "t0",
      parent_turn_id: null,
      depth_index: 0,
      pov_actor_id: "char_persona",
    });
    const t1 = makeTurn({
      id: "t1",
      parent_turn_id: "t0",
      depth_index: 1,
      pov_actor_id: "char_viktor",
    });
    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Ensemble",
        world_id: "w1",
        character_id: "char_viktor",
        persona_id: "pers_1",
        persona_character_id: "char_persona",
        active_pov_actor_id: "char_viktor",
        active_leaf_turn_id: "t1",
        persona_snapshot: PERSONA,
        created_at: "",
      },
      active_branch_turns: [t0, t1],
      all_turn_nodes: [t0, t1],
      current_world_snapshot: t1.world_snapshot,
      current_character_state: null,
      character_records: {
        char_persona: makeChar({
          id: "char_persona",
          name: "Valerie Wells",
          character_scope: "campaign_persona",
        }),
        char_viktor: makeChar({ id: "char_viktor", name: "Viktor Vance" }),
      },
      active_location: LOC_DOCKS,
      neighbor_locations: [],
      visible_locations: [LOC_BAR, LOC_DOCKS],
      episodic_chunks: [],
    };

    const badge = resolvePovActorBadge({
      povActorId: "char_viktor",
      campaign: bundle.campaign,
      characterRecords: bundle.character_records,
    });
    expect(badge?.label).toBe("Viktor Vance");

    const graphHtml = ReactDOMServer.renderToStaticMarkup(
      <BranchGraphCanvas
        bundle={bundle}
        initialSelectedNodeId="t1"
        onZoomToTurn={vi.fn()}
        onSwitchTimeline={vi.fn()}
        onBranchFromTurn={vi.fn()}
      />
    );
    expect(graphHtml).toContain('data-pov-actor-id="char_viktor"');
    expect(graphHtml).toContain("POV: Viktor Vance");
  });
});
