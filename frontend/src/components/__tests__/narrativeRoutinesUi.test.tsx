import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  GmChatMessage,
  GmMovementProposal,
  LocationEdge,
  LocationNode,
  PartyRecord,
  PostTurnStateDelta,
  TurnNodeRecord,
  WorldRecord,
} from "../../types";
import {
  getAutoExtractedRoutineEventsFromTurn,
  getExcusedDepartureEventsFromTurn,
} from "../../utils/movementHelpers";
import { GmMovementProposalCard } from "../chat/GmMovementProposalCard";
import { GmTalkDrawer } from "../chat/GmTalkDrawer";
import { TurnCard } from "../chat/TurnCard";
import { AgentChangesModal } from "../inspector/AgentChangesModal";
import { MovementPlanEditor } from "../party/MovementPlanEditor";
import { PartyManagementModal } from "../party/PartyManagementModal";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { NewCampaignModal } from "../NewCampaignModal";
import { WorldInspectorModal } from "../world/WorldInspectorModal";
import { MECHANICS_ARTICLES } from "../world/mechanics/mechanicsCatalog";

const HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Station Hub",
  summary: "Main plaza",
  description: "Busy station.",
  environmental_tags: [],
  is_starting_location: true,
  ui_x: 120,
  ui_y: 120,
  is_visited: true,
};

const ALLEY: LocationNode = {
  id: "loc_alley",
  world_id: "w1",
  name: "East Alley",
  summary: "Dim passage",
  description: "Steamy vents.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
  ui_x: 340,
  ui_y: 120,
  is_visited: false,
};

const VAULT: LocationNode = {
  id: "loc_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Hidden vault",
  description: "Classified.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: false,
  ui_x: 560,
  ui_y: 120,
  is_visited: false,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_alley",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: ALLEY.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_alley_hub",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: HUB.id,
    direction_label: "West",
    compass_direction: "W",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_alley_vault",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: VAULT.id,
    direction_label: "Hatch",
    compass_direction: "S",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
];

function makeChar(id: string, name: string, tagline: string): CharacterRecord {
  return {
    id,
    version: 1,
    world_id: "w1",
    name,
    tagline,
    physical_appearance: "Utilitarian jacket.",
    core_persona: "Sharp operative.",
    communication_style: ["Terse"],
    quirks_flaws: [],
    moral_code: ["Neutral"],
    baseline_psyche: {
      mood_label: "Focused",
      valence: 0,
      arousal: 0.4,
      core_drive: "Fix the relay",
      core_fear: "Lose the crew",
      default_want: "Check diagnostics",
      default_plan: "Inspect relay",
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
}

const KIRA = makeChar("char_kira", "Kira", "Engineer");
const SOLIS = makeChar("char_solis", "Solis", "Courier");

function makeSnap(cid: string, locId: string): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: cid,
    current_location_id: locId,
    mood_label: "Steady",
    valence: 0,
    arousal: 0.2,
    active_want: "Hold",
    active_plan: "Wait",
    relationship_notes: {},
    equipped: [],
    inventory: [],
    unlocked_persona_keys: [],
    persona_knowledge_provenance: {},
    physical_stance: "standing",
    physical_context: "",
  };
}

function makeWorld(startingTimestamp: string, locs: LocationNode[]): WorldRecord {
  return {
    id: "w1",
    name: "Clock World",
    global_rules: {
      genre: "Sci-Fi",
      setting_overview: "Orbital market station.",
      tech_or_magic_rules: "Standard",
      tone: "Grounded",
      starting_timestamp: startingTimestamp,
      describe_on_first_visit: true,
      auto_spawn_props_on_search_crit: false,
      auto_extract_party_routines: false,
    },
    containers: [],
    locations: locs,
    edges: EDGES,
    lore_nodes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeTurnAndBundle(opts: {
  unlockLore: boolean;
  movementEvents: NonNullable<PostTurnStateDelta["party_event_delta"]>["movement_events"];
}): { turn: TurnNodeRecord; bundle: CampaignStateBundle } {
  const world = makeWorld("2084-06-15 08:15", [HUB, ALLEY, VAULT]);
  const postTurn: PostTurnStateDelta = {
    elapsed_minutes: 5,
    transition_type: "stay",
    scene_flags_updated: [],
    party_event_delta: {
      action_kind: null,
      invite_outcomes: [],
      formed_party_ids: [],
      updated_party_ids: [],
      disbanded_party_ids: [],
      departed_member_ids: [],
      stayed_behind_ids: [],
      followed_player_ids: [],
      notes: [],
      movement_events: opts.movementEvents,
    },
  };

  const turn: TurnNodeRecord = {
    id: "t1",
    campaign_id: "c1",
    parent_turn_id: "t0",
    depth_index: 1,
    actor_id: KIRA.id,
    user_message: "Carry on then.",
    raw_prose: "Solis nods apologetically and slips away from the hub.",
    cognition: {
      recall: "",
      feeling: "Pressured",
      valence: 0.1,
      arousal: 0.6,
      want: "Depart",
      plan: "Excuse self",
      travel_intent: "excuse_self",
    },
    pre_turn: {
      user_sentiment: "calm",
      subtext_interpretation: "Staying put",
      mentioned_entities: [],
      memory_search_queries: [],
      active_speaker_id: KIRA.id,
      speaker_order: [KIRA.id],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    post_turn: postTurn,
    world_snapshot: {
      turn_id: "t1",
      world_timestamp: "2084-06-15 08:15",
      active_location_id: HUB.id,
      scene_flags: [],
      campaign_elapsed_minutes: 15,
      visited_location_ids: [HUB.id],
      revealed_edge_ids: ["e_hub_alley"],
      parties: [],
    },
    character_state: makeSnap(KIRA.id, HUB.id),
    character_states: {
      [KIRA.id]: makeSnap(KIRA.id, HUB.id),
      [SOLIS.id]: makeSnap(SOLIS.id, ALLEY.id),
    },
    recalled_items: [],
    created_at: "2026-01-01T00:00:00Z",
  };

  const bundle: CampaignStateBundle = {
    campaign: {
      id: "c1",
      name: "Test Camp",
      world_id: world.id,
      character_id: KIRA.id,
      active_leaf_turn_id: turn.id,
      world_name: world.name,
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: opts.unlockLore,
        auto_spawn_props_on_search_crit: false,
        auto_extract_party_routines: true,
      },
      created_at: "2026-01-01T00:00:00Z",
    },
    current_world_snapshot: turn.world_snapshot,
    current_character_state: makeSnap(KIRA.id, HUB.id),
    active_branch_turns: [turn],
    all_turn_nodes: [turn],
    character_states: turn.character_states,
    character_records: { [KIRA.id]: KIRA, [SOLIS.id]: SOLIS },
    present_character_ids: [KIRA.id],
    active_location: HUB,
    neighbor_locations: [],
    visible_locations: opts.unlockLore ? [HUB, ALLEY, VAULT] : [HUB, ALLEY],
    visible_edges: opts.unlockLore ? EDGES : EDGES.filter((e) => !e.is_secret),
    episodic_chunks: [],
  };
  return { turn, bundle };
}

describe("Feature #4: Narrative Routine Intent & Excused Departures UI", () => {
  it("extracts excused_departure & auto_extracted_routine events and masks TurnCard & AgentChangesModal in Player Mode", () => {
    const { turn, bundle } = makeTurnAndBundle({
      unlockLore: false,
      movementEvents: [
        {
          unit_kind: "solo",
          unit_id: SOLIS.id,
          unit_name: "Solis",
          kind: "excused_departure",
          from_location_id: HUB.id,
          to_location_id: VAULT.id,
          next_waypoint_id: VAULT.id,
          note: "Solis excused themselves and headed toward Secret Vault.",
        },
        {
          unit_kind: "party",
          unit_id: "p_scouts",
          unit_name: "Scouts",
          party_id: "p_scouts",
          kind: "auto_extracted_routine",
          from_location_id: HUB.id,
          to_location_id: VAULT.id,
          next_waypoint_id: VAULT.id,
          note: "Scouts adopted a 2-stop daily routine toward Secret Vault.",
        },
      ],
    });

    expect(getExcusedDepartureEventsFromTurn(turn.post_turn)).toHaveLength(1);
    expect(getAutoExtractedRoutineEventsFromTurn(turn.post_turn)).toHaveLength(1);

    const turnHtmlPlayer = renderToStaticMarkup(
      <TurnCard
        turn={turn}
        turnIdx={1}
        bundle={bundle}
        character={KIRA}
        allCampaignCharacters={[KIRA, SOLIS]}
        presentCharacterIds={[KIRA.id]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        lastTurnId={turn.id}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onDeleteLast={() => {}}
        onOpenAgentModal={() => {}}
      />
    );
    expect(turnHtmlPlayer).toContain("turn-departure-pill");
    expect(turnHtmlPlayer).toContain("Solis excused themselves and left.");
    expect(turnHtmlPlayer).not.toContain("Secret Vault");

    const { turn: turnGm, bundle: bundleGm } = makeTurnAndBundle({
      unlockLore: true,
      movementEvents: turn.post_turn!.party_event_delta!.movement_events,
    });
    const turnHtmlGm = renderToStaticMarkup(
      <TurnCard
        turn={turnGm}
        turnIdx={1}
        bundle={bundleGm}
        character={KIRA}
        allCampaignCharacters={[KIRA, SOLIS]}
        presentCharacterIds={[KIRA.id]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        lastTurnId={turnGm.id}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onCheckoutTurn={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSwipeRegenerate={() => {}}
        onDeleteLast={() => {}}
        onOpenAgentModal={() => {}}
      />
    );
    expect(turnHtmlGm).toContain("Secret Vault");

    const agentHtmlPlayer = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: turn.id, agentKey: "clerk" }}
        bundle={bundle}
        onClose={() => {}}
      />
    );
    expect(agentHtmlPlayer).toContain("Solis excused themselves and left.");
    expect(agentHtmlPlayer).toContain("Scouts adopted a scheduled routine.");
    expect(agentHtmlPlayer).not.toContain("Secret Vault");
  });

  it("renders GmMovementProposalCard across pending Mode 2/Mode 1/Clear, hidden-stop warning, confirmed, cancelled, and inside GmTalkDrawer", () => {
    const propRoutine: GmMovementProposal = {
      id: "mp_routine",
      status: "pending",
      has_hidden_secret_stops: true,
      draft: {
        unit_kind: "character",
        unit_id: SOLIS.id,
        unit_name: "Solis",
        action: "set",
        mode: "routine",
        target_location_ids: [],
        routine_entries: [
          { target_time: "09:00", location_id: "__secret__", label: "Drop" },
          { target_time: "12:00", location_id: ALLEY.id, label: "Lunch" },
        ],
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1.0,
        rationale: "Moves Solis to East Alley for lunch.",
      },
      created_at: "2026-01-01T00:00:00Z",
    };

    const propManual: GmMovementProposal = {
      id: "mp_manual",
      status: "pending",
      draft: {
        unit_kind: "party",
        unit_id: "p1",
        unit_name: "Scouts",
        action: "set",
        mode: "manual",
        target_location_ids: [HUB.id, ALLEY.id],
        routine_entries: [],
        loop: true,
        dwell_minutes: 15,
        unit_speed_modifier: 1.25,
        rationale: "Cycle between Hub and East Alley.",
      },
      created_at: "2026-01-01T00:00:00Z",
    };

    const propConfirmed: GmMovementProposal = {
      ...propManual,
      id: "mp_done",
      status: "confirmed",
    };
    const propCancelled: GmMovementProposal = {
      ...propManual,
      id: "mp_cancel",
      status: "cancelled",
      draft: { ...propManual.draft, action: "clear" },
    };

    const routineHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propRoutine}
        unlockLore={false}
        visibleLocations={[HUB, ALLEY]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        visitedLocationIds={[HUB.id]}
        activeLocationId={HUB.id}
      />
    );
    expect(routineHtml).toContain("Proposed Daily Routine");
    expect(routineHtml).toContain("routine-stops-editor");
    expect(routineHtml).toContain("Hidden or unrevealed stops were redacted in Player Mode");
    expect(routineHtml).toContain("Confirm &amp; Apply");

    const manualHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propManual}
        unlockLore={false}
        visibleLocations={[HUB, ALLEY]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
      />
    );
    expect(manualHtml).toContain("Proposed Waypoint Route");
    expect(manualHtml).toContain("Loop patrol");
    expect(manualHtml).toContain("Station Hub");

    const confirmedHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propConfirmed}
        unlockLore={false}
        onOpenPartyModal={() => {}}
      />
    );
    expect(confirmedHtml).toContain("Applied waypoint route");
    expect(confirmedHtml).toContain("Open Party Modal");
    expect(confirmedHtml).toContain('aria-expanded="false"');
    expect(confirmedHtml).not.toContain("Cycle between Hub and East Alley.");

    const confirmedExpandedHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propConfirmed}
        unlockLore={false}
        visibleLocations={[HUB, ALLEY]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        defaultExpanded
        onOpenPartyModal={() => {}}
      />
    );
    expect(confirmedExpandedHtml).toContain('aria-expanded="true"');
    expect(confirmedExpandedHtml).toContain("Cycle between Hub and East Alley.");
    expect(confirmedExpandedHtml).toContain("Station Hub");
    expect(confirmedExpandedHtml).toContain("East Alley");
    expect(confirmedExpandedHtml).toContain("Loop patrol");

    const cancelledHtml = renderToStaticMarkup(
      <GmMovementProposalCard proposal={propCancelled} unlockLore={false} />
    );
    expect(cancelledHtml).toContain("Movement plan proposal dismissed");
    expect(cancelledHtml).toContain('aria-expanded="false"');

    const redactedResolvedHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={{ ...propRoutine, status: "cancelled" }}
        unlockLore={false}
        visibleLocations={[HUB, ALLEY]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        defaultExpanded
      />
    );
    expect(redactedResolvedHtml).toContain("Hidden / Unrevealed Location");
    expect(redactedResolvedHtml).not.toContain("Moves Solis to East Alley for lunch.");

    const msgWithProposal: GmChatMessage = {
      id: "m1",
      campaign_id: "c1",
      anchor_turn_id: "t1",
      role: "assistant",
      content: "Staged a movement update for you.",
      mentions: [],
      sources: [],
      proposals: [],
      movement_proposals: [propManual],
      created_at: "2026-01-01T00:00:00Z",
    };

    const drawerHtml = renderToStaticMarkup(
      <GmTalkDrawer
        campaignTitle="Camp"
        worldName="Clock World"
        unlockLore={false}
        isClosing={false}
        isExpanded={false}
        isCampaignStreaming={false}
        messages={[msgWithProposal]}
        isLoading={false}
        isStreaming={false}
        streamingText=""
        streamingSources={[]}
        error={null}
        clearConfirm={false}
        isClearing={false}
        copiedId={null}
        expandedSources={{}}
        modelMeta={null}
        onInsertAtTrigger={vi.fn()}
        onClearChat={vi.fn()}
        onCopyMessage={vi.fn()}
        onToggleSources={vi.fn()}
        onDismissError={vi.fn()}
        onToggleExpanded={vi.fn()}
        onMinimize={vi.fn()}
        visibleLocations={[HUB, ALLEY]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        onConfirmMovementProposal={vi.fn()}
        onCancelMovementProposal={vi.fn()}
        onOpenPartyModal={vi.fn()}
      />
    );
    expect(drawerHtml).toContain("gm-movement-proposal-card");
    expect(drawerHtml).toContain("Cycle between Hub and East Alley.");
  });

  it("renders auto_extract_party_routines in WorldInspectorModal and Magic Wand controls in MovementPlanEditor, PartyManagementModal & NewCampaignModal", () => {
    const world = makeWorld("2084-06-15 08:00", [HUB, ALLEY, VAULT]);

    const worldSettingsHtml = renderToStaticMarkup(
      <WorldInspectorModal
        world={world}
        mode="campaign"
        initialTab="settings"
        campaignWorldSettings={{
          describe_on_first_visit: true,
          unlock_lore: true,
          auto_extract_party_routines: true,
        }}
        onSaveCampaignWorldSettings={() => {}}
        onClose={() => {}}
        onSaved={() => {}}
      />
    );
    expect(worldSettingsHtml).toContain("Auto-extract routines when NPC parties form");

    const editorWithWand = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        worldTimestamp="2084-06-15 08:00"
        onSave={async () => {}}
        onSuggest={async () => ({
          mode: "routine",
          routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Walk" }],
          target_location_ids: [],
          loop: false,
          dwell_minutes: 0,
          unit_speed_modifier: 1,
          rationale: "Test",
          clock_parseable: true,
        })}
      />
    );
    expect(editorWithWand).toContain("btn-ai-assist");
    expect(editorWithWand).toContain("<span>Suggest</span>");
    expect(editorWithWand).not.toContain("AI Suggest");

    const editorWithoutWand = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        worldTimestamp="2084-06-15 08:00"
        onSave={async () => {}}
      />
    );
    expect(editorWithoutWand).not.toContain("btn-ai-assist");
    expect(editorWithoutWand).not.toContain("<span>Suggest</span>");

    const npcParty: PartyRecord = {
      id: "p_npc",
      name: "Night Shift",
      leader_id: KIRA.id,
      member_ids: [KIRA.id, SOLIS.id],
      location_id: HUB.id,
    };

    const partyHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen={true}
        onClose={() => {}}
        campaignId="c1"
        parties={[npcParty]}
        activeLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        presentCharacterIds={[]}
        characterRecords={{ [KIRA.id]: KIRA, [SOLIS.id]: SOLIS }}
        characterStates={{
          [KIRA.id]: makeSnap(KIRA.id, HUB.id),
          [SOLIS.id]: makeSnap(SOLIS.id, HUB.id),
        }}
        worldTimestamp="2084-06-15 08:00"
        onSubmitPartyTurn={() => {}}
        onOverrideCharacterLocation={() => {}}
        onCreateNpcParty={() => {}}
        onDisbandNpcParty={() => {}}
        onSuggestMovementPlan={async () => ({
          mode: "routine",
          routine_entries: [],
          target_location_ids: [],
          loop: false,
          dwell_minutes: 0,
          unit_speed_modifier: 1,
          rationale: "",
          clock_parseable: true,
        })}
      />
    );
    expect(partyHtml).toContain("Create NPC Party");
    expect(partyHtml).toContain("Night Shift");

    const wizardSupportedHtml = renderToStaticMarkup(
      <NewCampaignModal
        worlds={[world]}
        characters={[KIRA, SOLIS]}
        personas={[]}
        initialWorldId={world.id}
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(wizardSupportedHtml).toContain("Clock World");

    // In-app Mechanics Catalog sync check
    const partiesTopic = MECHANICS_ARTICLES.find((t) => t.id === "spatial-parties");
    const gmTopic = MECHANICS_ARTICLES.find((t) => t.id === "gm-neuromancer");
    expect(partiesTopic).toBeDefined();
    expect(gmTopic).toBeDefined();
    expect(JSON.stringify(partiesTopic)).toContain("excuse_self");
    expect(JSON.stringify(gmTopic)).toContain("propose_movement_plan");
    expect(JSON.stringify(gmTopic)).toContain("propose_world_lore_entry");
    expect(JSON.stringify(gmTopic)).not.toContain("propose_codex_entry");
  });

  it("renders disabled secret stop placeholder, masks Mode 1 secret proposal rationale, and shows Mode/Action switcher", () => {
    const secretStopsHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Mira"
        entries={[{ target_time: "09:00", location_id: "__secret__", label: null }]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        locations={[HUB, ALLEY]}
        edges={EDGES.filter((e) => !e.is_secret)}
        allowEmpty={true}
        hasSecretRedactedStops={true}
      />
    );
    expect(secretStopsHtml).toContain("Hidden / Unrevealed Location");
    expect(secretStopsHtml).toContain("Hidden in Player Mode");

    const mode1SecretProposal: GmMovementProposal = {
      id: "mprop_mode1_secret",
      status: "pending",
      has_hidden_secret_stops: false,
      created_at: "2084-06-15T08:00:00Z",
      draft: {
        unit_kind: "character",
        unit_id: KIRA.id,
        unit_name: "Kira",
        action: "set",
        mode: "manual",
        target_location_ids: [ALLEY.id, VAULT.id],
        routine_entries: [],
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1,
        rationale: "Move into Secret Vault through hidden door.",
      },
    };
    const cardHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={mode1SecretProposal}
        unlockLore={false}
        visibleLocations={[HUB, ALLEY, VAULT]}
        visibleEdges={EDGES}
        revealedEdgeIds={["e_hub_alley"]}
        visitedLocationIds={[HUB.id, ALLEY.id]}
        activeLocationId={ALLEY.id}
        worldTimestamp="2084-06-15 08:00"
      />
    );
    expect(cardHtml).not.toContain("Move into Secret Vault through hidden door.");
    expect(cardHtml).toContain("Daily Routine");
    expect(cardHtml).toContain("Manual Waypoints");
    expect(cardHtml).toContain("Clear Plan");
    expect(cardHtml).toContain("hidden/unrevealed locations");

    // Player Mode GmMovementProposalCard omits secret-only containers from routine location <optgroup>s
    const playerGroupedHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={{
          ...mode1SecretProposal,
          draft: {
            ...mode1SecretProposal.draft,
            mode: "routine",
            target_location_ids: [],
            routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: null }],
          },
        }}
        unlockLore={false}
        visibleLocations={[
          { ...HUB, container_id: "c_public" },
          { ...ALLEY, container_id: "c_public" },
          { ...VAULT, container_id: "c_secret_bunker" },
        ]}
        visibleContainers={[
          {
            id: "c_public",
            world_id: "w1",
            name: "Market Block",
            description: "",
            environmental_tags: [],
            depth: 1,
            parent_container_id: null,
          },
          {
            id: "c_secret_bunker",
            world_id: "w1",
            name: "Syndicate Vault Wing",
            description: "",
            environmental_tags: [],
            depth: 1,
            parent_container_id: null,
          },
        ]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_alley"]}
        visitedLocationIds={[HUB.id, ALLEY.id]}
        activeLocationId={ALLEY.id}
        worldTimestamp="2084-06-15 08:00"
      />
    );
    expect(playerGroupedHtml).toContain('<optgroup label="Market Block">');
    expect(playerGroupedHtml).not.toContain("Syndicate Vault Wing");
  });
});
