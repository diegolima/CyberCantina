import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  GmMovementProposal,
  LocationEdge,
  LocationNode,
  MovementPlan,
  PartyRecord,
  PostTurnStateDelta,
  TurnNodeRecord,
  WorldRecord,
} from "../../types";
import { formatTransitStatusLabel } from "../../utils/movementHelpers";
import {
  getRouteDepartureEventsFromTurn,
  isGmProposalRouteDepartureEligible,
  isRouteDepartureEligible,
} from "../../utils/scheduleHelpers";
import { GmMovementProposalCard } from "../chat/GmMovementProposalCard";
import { TurnCard } from "../chat/TurnCard";
import { formatMaskedExcusedDepartures } from "../chat/turnCard/turnCardHelpers";
import { ClerkChangesModalView } from "../inspector/agentChanges/ClerkChangesModalView";
import { ScheduleEditor } from "../party/ScheduleEditor";
import { ScheduleStatusStrip } from "../party/ScheduleStatusStrip";
import {
  CampaignCharacterScheduleTab,
  type CodexCharacterScheduleContext,
} from "../world/codexCharacter/CampaignCharacterScheduleTab";
import { MECHANICS_ARTICLES } from "../world/mechanics/mechanicsCatalog";

const HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Station Hub",
  summary: "Main plaza",
  description: "Busy station.",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
  ui_x: 100,
  ui_y: 100,
};

const PLAZA: LocationNode = {
  id: "loc_plaza",
  world_id: "w1",
  name: "Market Plaza",
  summary: "Public plaza",
  description: "Open stalls.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
  is_visited: true,
  ui_x: 320,
  ui_y: 100,
};

const VAULT: LocationNode = {
  id: "loc_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Classified",
  description: "Hidden bunker.",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: false,
  ui_x: 540,
  ui_y: 100,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_plaza",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: PLAZA.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_plaza_hub",
    world_id: "w1",
    from_location_id: PLAZA.id,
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
    id: "e_plaza_vault",
    world_id: "w1",
    from_location_id: PLAZA.id,
    to_location_id: VAULT.id,
    direction_label: "Down",
    compass_direction: "S",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
];

const KIRA: CharacterRecord = {
  id: "char_kira",
  name: "Kira",
  tagline: "Courier",
  core_persona: "Sharp courier.",
  age: "28",
  baseline_psyche: {
    mood_label: "Calm",
    valence: 0,
    arousal: 0.2,
    core_drive: "Freedom",
    core_fear: "Traps",
    default_want: "Deliver",
    default_plan: "Move",
  },
  tags: [],
  version: 1,
  inventory: [],
  initial_message: "",
  voice_anchors: [],
  memory_shards: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

const SOLIS: CharacterRecord = { ...KIRA, id: "char_solis", name: "Solis" };

const makePlan = (overrides: Partial<MovementPlan> = {}): MovementPlan => ({
  mode: "manual",
  target_location_ids: [PLAZA.id],
  route_stops: [{ location_id: PLAZA.id, label: "Plaza Run", linger_minutes: 0 }],
  routine_entries: [],
  appointments: [],
  loop: false,
  dwell_minutes: 0,
  unit_speed_modifier: 1,
  known_secret_links: [],
  bypass_blocked_links: [],
  status: "paused_on_scene",
  status_reason: null,
  target_index: 0,
  waypoints: [HUB.id, PLAZA.id],
  leg_elapsed_minutes: 0,
  dwell_remaining_minutes: 0,
  in_transit: false,
  depart_next_turn: true,
  ...overrides,
});

const makeSnap = (
  cid: string,
  locId: string,
  plan: MovementPlan | null = null
): CharacterStateSnapshot => ({
  turn_id: "t1",
  character_id: cid,
  current_location_id: locId,
  mood_label: "Neutral",
  valence: 0,
  arousal: 0.2,
  active_want: "Go",
  active_plan: "Leave",
  relationship_notes: {},
  equipped: [],
  inventory: [],
  unlocked_persona_keys: [],
  persona_knowledge_provenance: {},
  physical_stance: "standing",
  physical_context: "",
  movement_plan: plan,
});

function makeTurnAndBundle(opts: {
  unlockLore: boolean;
  note?: string;
  toLocId?: string;
}): { turn: TurnNodeRecord; bundle: CampaignStateBundle } {
  const world: WorldRecord = {
    id: "w1",
    name: "Sector 9",
    global_rules: {
      genre: "Sci-Fi",
      tone: "Grounded",
      setting_overview: "Hub",
      tech_or_magic_rules: "Standard",
      starting_timestamp: "2084-06-15 08:00",
      describe_on_first_visit: true,
      auto_spawn_props_on_search_crit: false,
      auto_extract_party_routines: false,
    },
    containers: [],
    locations: opts.unlockLore ? [HUB, PLAZA, VAULT] : [HUB, PLAZA],
    edges: opts.unlockLore ? EDGES : EDGES.filter((e) => !e.is_secret),
    lore_nodes: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const postTurn: PostTurnStateDelta = {
    elapsed_minutes: 5,
    new_world_timestamp: "2084-06-15 08:05",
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
      movement_events: [
        {
          unit_kind: "solo",
          unit_id: SOLIS.id,
          unit_name: "Solis",
          kind: "route_departure",
          from_location_id: PLAZA.id,
          to_location_id: opts.toLocId ?? VAULT.id,
          next_waypoint_id: opts.toLocId ?? VAULT.id,
          note: opts.note ?? "Solis departed toward Secret Vault.",
        },
      ],
    },
  };
  const turn: TurnNodeRecord = {
    id: "t1",
    campaign_id: "c1",
    parent_turn_id: null,
    depth_index: 1,
    actor_id: KIRA.id,
    user_message: "What next?",
    raw_prose: "Solis walks away.",
    cognition: {
      recall: "",
      feeling: "Neutral",
      valence: 0,
      arousal: 0.2,
      want: "Go",
      plan: "Depart",
      travel_intent: "stay_behind",
    },
    pre_turn: {
      user_sentiment: "calm",
      subtext_interpretation: "Stay",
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
      world_timestamp: "2084-06-15 08:05",
      active_location_id: HUB.id,
      scene_flags: [],
      campaign_elapsed_minutes: 5,
      visited_location_ids: [HUB.id, PLAZA.id],
      revealed_edge_ids: ["e_hub_plaza"],
      parties: [],
    },
    character_state: makeSnap(KIRA.id, HUB.id),
    character_states: {
      [KIRA.id]: makeSnap(KIRA.id, HUB.id),
      [SOLIS.id]: makeSnap(SOLIS.id, opts.toLocId ?? VAULT.id),
    },
    recalled_items: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  const bundle: CampaignStateBundle = {
    campaign: {
      id: "c1",
      name: "Route Test",
      world_id: world.id,
      character_id: KIRA.id,
      active_leaf_turn_id: "t1",
      world_name: world.name,
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: opts.unlockLore,
        auto_spawn_props_on_search_crit: false,
        auto_extract_party_routines: false,
      },
      created_at: "2026-01-01T00:00:00Z",
    },
    current_world_snapshot: turn.world_snapshot,
    current_character_state: turn.character_state!,
    active_branch_turns: [turn],
    all_turn_nodes: [turn],
    character_states: turn.character_states,
    character_records: { [KIRA.id]: KIRA, [SOLIS.id]: SOLIS },
    present_character_ids: [KIRA.id],
    active_location: HUB,
    neighbor_locations: [],
    visible_locations: world.locations,
    visible_edges: world.edges,
    episodic_chunks: [],
  };
  return { turn, bundle };
}

describe("Opt-In Next-Turn Route Departure UI", () => {
  it("validates isRouteDepartureEligible and isGmProposalRouteDepartureEligible across edge cases", () => {
    const base = {
      currentLocationId: HUB.id,
      playerLocationId: HUB.id,
      routeStops: [{ location_id: PLAZA.id, label: null, linger_minutes: 0 }],
      edges: EDGES.filter((e) => !e.is_secret),
      unlockLore: false,
      revealedEdgeIds: ["e_hub_plaza"],
    };
    expect(isRouteDepartureEligible(base)).toBe(true);
    expect(isRouteDepartureEligible({ ...base, draftMode: true })).toBe(false);
    expect(isRouteDepartureEligible({ ...base, isPausedInParty: true })).toBe(false);
    expect(isRouteDepartureEligible({ ...base, playerLocationId: PLAZA.id })).toBe(false);
    expect(
      isRouteDepartureEligible({ ...base, existingPlan: makePlan({ in_transit: true }) })
    ).toBe(false);
    expect(
      isRouteDepartureEligible({
        ...base,
        routeStops: [
          { location_id: HUB.id, label: null, linger_minutes: 10 },
          { location_id: PLAZA.id, label: null, linger_minutes: 0 },
        ],
      })
    ).toBe(false);
    expect(
      isRouteDepartureEligible({
        ...base,
        routeStops: [{ location_id: HUB.id, label: null, linger_minutes: 0 }],
      })
    ).toBe(false);
    expect(
      isRouteDepartureEligible({
        ...base,
        edges: [{ ...EDGES[0], is_blocked: true }],
      })
    ).toBe(false);

    const npcParty: PartyRecord = {
      id: "p_npc",
      name: "Watch",
      leader_id: SOLIS.id,
      member_ids: [SOLIS.id, KIRA.id],
      location_id: HUB.id,
    };
    expect(
      isGmProposalRouteDepartureEligible({
        action: "set",
        unitKind: "character",
        unitId: KIRA.id,
        parties: [],
        characterStates: { [KIRA.id]: makeSnap(KIRA.id, HUB.id) },
        ...base,
      })
    ).toBe(true);
    expect(
      isGmProposalRouteDepartureEligible({
        action: "set",
        unitKind: "character",
        unitId: KIRA.id,
        parties: [npcParty],
        characterStates: { [KIRA.id]: makeSnap(KIRA.id, HUB.id) },
        ...base,
      })
    ).toBe(false);
    // Bypass override from an existing plan does not carry into GM proposal eligibility
    expect(
      isGmProposalRouteDepartureEligible({
        action: "set",
        unitKind: "character",
        unitId: KIRA.id,
        parties: [],
        characterStates: {
          [KIRA.id]: makeSnap(
            KIRA.id,
            HUB.id,
            makePlan({
              bypass_blocked_links: [
                { from_location_id: HUB.id, to_location_id: PLAZA.id, bidirectional: true },
              ],
            })
          ),
        },
        ...base,
        edges: [{ ...EDGES[0], is_blocked: true }],
      })
    ).toBe(false);
  });

  it("renders Depart next turn toggle in ScheduleEditor when eligible, hides in draftMode/Stop-0 linger/in-party, and updates status badge", () => {
    const armedPlan = makePlan({ depart_next_turn: true });
    const unarmedPlan = makePlan({ depart_next_turn: false });

    const locNames = { [HUB.id]: HUB.name, [PLAZA.id]: PLAZA.name };
    expect(formatTransitStatusLabel(armedPlan, locNames)).toBe("Departing next turn");
    expect(formatTransitStatusLabel(unarmedPlan, locNames)).toBe("Paused (on scene)");

    const statusStripHtml = renderToStaticMarkup(
      <ScheduleStatusStrip
        currentLocationId={HUB.id}
        currentLocation={HUB}
        worldTimestamp="2084-06-15 08:00"
        existingPlan={armedPlan}
        edges={EDGES}
        locNameById={{ [HUB.id]: HUB.name, [PLAZA.id]: PLAZA.name }}
      />
    );
    expect(statusStripHtml).toContain("Departing next turn");

    const eligibleHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId={KIRA.id}
        unitLabel="Kira"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        existingPlan={armedPlan}
        locations={[HUB, PLAZA]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        unlockLore={false}
        isLocked={false}
        worldTimestamp="2084-06-15 08:00"
      />
    );
    expect(eligibleHtml).toContain("Depart next turn");
    expect(eligibleHtml).toMatch(/checked=""[^>]*\/><span>Depart next turn<\/span>/);

    const unarmedHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId={KIRA.id}
        unitLabel="Kira"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        existingPlan={unarmedPlan}
        locations={[HUB, PLAZA]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        unlockLore={false}
        isLocked={false}
        worldTimestamp="2084-06-15 08:00"
      />
    );
    expect(unarmedHtml).toContain("Depart next turn");
    expect(unarmedHtml).not.toMatch(/checked=""[^>]*\/><span>Depart next turn<\/span>/);

    const draftHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId={KIRA.id}
        unitLabel="Kira"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        existingPlan={armedPlan}
        locations={[HUB, PLAZA]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        unlockLore={false}
        isLocked={false}
        worldTimestamp="2084-06-15 08:00"
        draftMode={true}
      />
    );
    expect(draftHtml).not.toContain("Depart next turn");

    const stop0LingerPlan = makePlan({
      route_stops: [
        { location_id: HUB.id, label: "Wait", linger_minutes: 15 },
        { location_id: PLAZA.id, label: "Go", linger_minutes: 0 },
      ],
      depart_next_turn: false,
    });
    const lingerHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId={KIRA.id}
        unitLabel="Kira"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        existingPlan={stop0LingerPlan}
        locations={[HUB, PLAZA]}
        edges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        unlockLore={false}
        isLocked={false}
        worldTimestamp="2084-06-15 08:00"
      />
    );
    expect(lingerHtml).not.toContain("Depart next turn");

    // In-party character with existingPlan = null hides Depart next turn in CampaignCharacterScheduleTab
    const npcParty: PartyRecord = {
      id: "p_npc",
      name: "Couriers",
      leader_id: SOLIS.id,
      member_ids: [SOLIS.id, KIRA.id],
      location_id: HUB.id,
    };
    const scheduleContext: CodexCharacterScheduleContext = {
      containers: [],
      parties: [npcParty],
      activeLocationId: HUB.id,
      edges: EDGES.filter((e) => !e.is_secret),
      revealedEdgeIds: ["e_hub_plaza"],
      visitedLocationIds: [HUB.id, PLAZA.id],
      worldTimestamp: "2084-06-15 08:00",
    };
    const tabHtml = renderToStaticMarkup(
      <CampaignCharacterScheduleTab
        character={KIRA}
        state={makeSnap(KIRA.id, HUB.id, null)}
        locations={[HUB, PLAZA]}
        unlockLore={false}
        isMutatingLocked={false}
        isActive={true}
        scheduleContext={scheduleContext}
      />
    );
    expect(tabHtml).not.toContain("Depart next turn");
  });

  it("renders Depart next turn in GmMovementProposalCard across eligible/ineligible/terminal states", () => {
    const propSet: GmMovementProposal = {
      id: "mp_1",
      status: "pending",
      has_hidden_secret_stops: false,
      created_at: "2084-06-15T08:00:00Z",
      draft: {
        unit_kind: "character",
        unit_id: KIRA.id,
        unit_name: "Kira",
        action: "set",
        mode: "manual",
        target_location_ids: [PLAZA.id],
        route_stops: [{ location_id: PLAZA.id, label: "Plaza", linger_minutes: 0 }],
        routine_entries: [],
        appointments: [],
        loop: false,
        dwell_minutes: 0,
        depart_next_turn: true,
        unit_speed_modifier: 1,
        rationale: "Leave next turn.",
      },
    };
    const cardHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propSet}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        activeLocationId={HUB.id}
        characterStates={{ [KIRA.id]: makeSnap(KIRA.id, HUB.id) }}
      />
    );
    expect(cardHtml).toContain("Depart next turn");
    expect(cardHtml).toMatch(/checked=""[^>]*\/><span>Depart next turn<\/span>/);

    const offscreenHiddenHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propSet}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        activeLocationId={PLAZA.id}
        characterStates={{ [KIRA.id]: makeSnap(KIRA.id, HUB.id) }}
      />
    );
    expect(offscreenHiddenHtml).not.toContain("Depart next turn");

    const partyMemberHiddenHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={propSet}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        activeLocationId={HUB.id}
        parties={[
          {
            id: "p1",
            name: "Group",
            leader_id: SOLIS.id,
            member_ids: [SOLIS.id, KIRA.id],
            location_id: HUB.id,
          },
        ]}
        characterStates={{ [KIRA.id]: makeSnap(KIRA.id, HUB.id) }}
      />
    );
    expect(partyMemberHiddenHtml).not.toContain("Depart next turn");

    const clearHiddenHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={{ ...propSet, draft: { ...propSet.draft, action: "clear" } }}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES.filter((e) => !e.is_secret)}
        revealedEdgeIds={["e_hub_plaza"]}
        activeLocationId={HUB.id}
        characterStates={{ [KIRA.id]: makeSnap(KIRA.id, HUB.id) }}
      />
    );
    expect(clearHiddenHtml).not.toContain("Depart next turn");

    const confirmedHtml = renderToStaticMarkup(
      <GmMovementProposalCard proposal={{ ...propSet, status: "confirmed" }} unlockLore={false} />
    );
    expect(confirmedHtml).toContain("Applied waypoint route");

    const cancelledHtml = renderToStaticMarkup(
      <GmMovementProposalCard proposal={{ ...propSet, status: "cancelled" }} unlockLore={false} />
    );
    expect(cancelledHtml).toContain("Movement plan proposal dismissed");
  });

  it("masks secret route_departure events in TurnCard & ClerkChangesModalView and keeps Codex Mechanics synced", () => {
    const { turn: turnPlayer, bundle: bundlePlayer } = makeTurnAndBundle({ unlockLore: false });
    expect(getRouteDepartureEventsFromTurn(turnPlayer.post_turn)).toHaveLength(1);

    const maskedPills = formatMaskedExcusedDepartures(turnPlayer, bundlePlayer);
    expect(maskedPills).toHaveLength(1);
    expect(maskedPills[0].safeText).toBe("Solis departed.");

    const turnHtmlPlayer = renderToStaticMarkup(
      <TurnCard
        turn={turnPlayer}
        turnIdx={1}
        bundle={bundlePlayer}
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
        lastTurnId={turnPlayer.id}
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
    expect(turnHtmlPlayer).toContain("Solis departed.");
    expect(turnHtmlPlayer).not.toContain("Secret Vault");

    const clerkPlayerHtml = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turnPlayer.id, agentKey: "clerk" }}
        bundle={bundlePlayer}
        turn={turnPlayer}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="clerk-title"
        onClose={() => {}}
      />
    );
    expect(clerkPlayerHtml).toContain("Solis departed.");
    expect(clerkPlayerHtml).not.toContain("Secret Vault");

    const { turn: turnGm, bundle: bundleGm } = makeTurnAndBundle({ unlockLore: true });
    const clerkGmHtml = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turnGm.id, agentKey: "clerk" }}
        bundle={bundleGm}
        turn={turnGm}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="clerk-title"
        onClose={() => {}}
      />
    );
    expect(clerkGmHtml).toContain("Solis departed toward Secret Vault.");

    const partiesTopic = MECHANICS_ARTICLES.find((a) => a.id === "spatial-parties");
    const gmTopic = MECHANICS_ARTICLES.find((a) => a.id === "gm-neuromancer");
    expect(JSON.stringify(partiesTopic)).toContain("Depart next turn");
    expect(JSON.stringify(gmTopic)).toContain("Depart next turn");

    // Visible destination note & chronological ordering with excused_departure
    const visibleCombinedTurn: TurnNodeRecord = {
      ...turnPlayer,
      post_turn: {
        ...turnPlayer.post_turn!,
        party_event_delta: {
          ...turnPlayer.post_turn!.party_event_delta!,
          movement_events: [
            {
              unit_kind: "solo",
              unit_id: SOLIS.id,
              unit_name: "Solis",
              kind: "route_departure",
              from_location_id: HUB.id,
              to_location_id: PLAZA.id,
              next_waypoint_id: PLAZA.id,
              note: "Solis departed toward Market Plaza.",
            },
            {
              unit_kind: "solo",
              unit_id: KIRA.id,
              unit_name: "Kira",
              kind: "excused_departure",
              from_location_id: HUB.id,
              to_location_id: PLAZA.id,
              next_waypoint_id: PLAZA.id,
              note: "Kira excused themselves and headed toward Market Plaza.",
            },
          ],
        },
      },
    };
    const combinedPills = formatMaskedExcusedDepartures(visibleCombinedTurn, bundlePlayer);
    expect(combinedPills.map((p) => p.safeText)).toEqual([
      "Solis departed toward Market Plaza.",
      "Kira excused themselves and headed toward Market Plaza.",
    ]);
  });
});
