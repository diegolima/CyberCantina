import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  MovementPlan,
  NeighborLocationView,
  Phase3TurnProgress,
  TurnNodeRecord,
} from "../../types";
import {
  collectAdjacentThresholdCharacterIds,
  collectBlockedKnockTargets,
} from "../../utils/knockSlashHelpers";
import { isBundledCharacterEligibleForRemoteMention } from "../../utils/bundledCastVisibility";
import {
  decomposeClientUserMessage,
  selectWhisperPickerCharacters,
} from "../../utils/mentions";
import {
  formatTransitStatusLabel,
  getThresholdKnockEventsFromTurn,
} from "../../utils/movementHelpers";
import { LiveStreamingTurnCard } from "../chat/LiveStreamingTurnCard";
import { TurnCard } from "../chat/TurnCard";
import { type LiveStreamState } from "../chat/chatHelpers";
import { buildReplayTurnOptions } from "../chat/hooks/useTurnEditAndActions";
import { TurnCognitionDrawer } from "../chat/turnCard/TurnCognitionDrawer";
import { TurnFooterBar } from "../chat/turnCard/TurnFooterBar";
import { TurnPreTurnBadges } from "../chat/turnCard/TurnPreTurnBadges";
import { computeAgentPillSpecs } from "../chat/turnCard/turnCardHelpers";
import { InspectorLocationCard } from "../inspector/InspectorLocationCard";
import { CharacterChangesModalView } from "../inspector/agentChanges/CharacterChangesModalView";
import { ClerkChangesModalView } from "../inspector/agentChanges/ClerkChangesModalView";
import { RouteStopsTable } from "../party/RouteStopsTable";
import { ProvidersProvider } from "../providers/ProvidersContext";
import { MECHANICS_ARTICLES } from "../world/mechanics/mechanicsCatalog";

const LOC_HALL: LocationNode = {
  id: "loc_hall",
  world_id: "w1",
  name: "Corridor 2B",
  summary: "Fluorescent hallway.",
  description: "Rain drums on the skylight.",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
  ui_x: 0,
  ui_y: 0,
};

const LOC_OFFICE: LocationNode = {
  id: "loc_office",
  world_id: "w1",
  name: "Captain Office",
  summary: "Locked office.",
  description: "Reinforced bulkhead door.",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: false,
  ui_x: 200,
  ui_y: 0,
};

const LOC_STAGING: LocationNode = {
  id: "loc_staging",
  world_id: "w1",
  name: "Dock Staging",
  summary: "Outer airlock vestibule.",
  description: "Bulkhead leading into Corridor 2B.",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: true,
  ui_x: -160,
  ui_y: 0,
};

const LOC_SECRET: LocationNode = {
  id: "loc_secret",
  world_id: "w1",
  name: "Secret Alcove",
  summary: "Hidden niche.",
  description: "Masked passage.",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: false,
  ui_x: 0,
  ui_y: 200,
};

function makeChar(id: string, name: string): CharacterRecord {
  return {
    id,
    version: 1,
    world_id: "w1",
    name,
    tagline: `${name} tagline`,
    physical_appearance: "Jacket",
    core_persona: "Sharp",
    communication_style: ["concise"],
    quirks_flaws: [],
    moral_code: [],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0,
      arousal: 0.3,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Guard the room",
      default_plan: "Stay put",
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
    created_at: "2026-12-15T00:00:00Z",
  };
}

const CHAR_LOCAL = makeChar("char_local", "Bryn Cole");
const CHAR_OFFICE = makeChar("char_office", "Elena Rostova");
const CHAR_VISITOR = makeChar("char_visitor", "Kaelen Vance");
const CHAR_SECRET = makeChar("char_secret", "Ghost Operative");
const CHAR_FAR = makeChar("char_far", "Mina Park");

function makeState(
  charId: string,
  locId: string,
  plan?: MovementPlan | null
): CharacterStateSnapshot {
  return {
    turn_id: "turn_1",
    character_id: charId,
    current_location_id: locId,
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.4,
    active_want: "Hold position",
    active_plan: "Wait",
    equipped: [],
    inventory: [],
    relationship_notes: {},
    movement_plan: plan ?? null,
    arc_objective: null,
  };
}

function makeNeighbor(
  edgeId: string,
  dest: LocationNode,
  opts?: { isBlocked?: boolean; isSecret?: boolean; dirLabel?: string }
): NeighborLocationView & { slot: "E" | "S" } {
  return {
    edge_id: edgeId,
    direction_label: opts?.dirLabel ?? "reinforced door",
    compass_direction: opts?.isSecret ? "S" : "E",
    distance_meters: 8,
    speed_modifier: 1,
    travel_mode: "walk",
    obstacles: ["Keypad lock"],
    is_blocked: opts?.isBlocked ?? true,
    is_secret: opts?.isSecret ?? false,
    destination: dest,
    slot: opts?.isSecret ? "S" : "E",
  };
}

function makeBundle(overrides?: Partial<CampaignStateBundle>): CampaignStateBundle {
  const waitingPlan: MovementPlan = {
    mode: "routine",
    target_location_ids: [LOC_HALL.id],
    target_index: 0,
    status: "waiting_at_threshold",
    blocked_target_location_id: LOC_HALL.id,
    status_reason: "Waiting outside Corridor 2B (door locked).",
    route_stops: [],
    appointments: [],
    routine_entries: [],
    waypoints: [],
    dwell_minutes: 0,
    unit_speed_modifier: 1,
    leg_elapsed_minutes: 0,
    dwell_remaining_minutes: 0,
    loop: false,
    in_transit: false,
    known_secret_links: [],
    bypass_blocked_links: [],
  };

  return {
    campaign: {
      id: "camp_1",
      world_id: "w1",
      name: "Threshold Test",
      character_id: CHAR_LOCAL.id,
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: false,
        remote_comms_enabled: false,
      },
      created_at: "2026-12-15T00:00:00Z",
    },
    active_branch_turns: [],
    all_turn_nodes: [],
    episodic_chunks: [],
    active_location: LOC_HALL,
    visible_locations: [LOC_HALL, LOC_OFFICE, LOC_STAGING],
    neighbor_locations: [
      makeNeighbor("edge_office", LOC_OFFICE, { isBlocked: true }),
      makeNeighbor("edge_staging", LOC_STAGING, { isBlocked: false }),
      makeNeighbor("edge_secret", LOC_SECRET, { isBlocked: true, isSecret: true }),
    ],
    present_character_ids: [CHAR_LOCAL.id],
    character_records: {
      [CHAR_LOCAL.id]: CHAR_LOCAL,
      [CHAR_OFFICE.id]: CHAR_OFFICE,
      [CHAR_VISITOR.id]: CHAR_VISITOR,
      [CHAR_SECRET.id]: CHAR_SECRET,
      [CHAR_FAR.id]: CHAR_FAR,
    },
    character_states: {
      [CHAR_LOCAL.id]: makeState(CHAR_LOCAL.id, LOC_HALL.id),
      [CHAR_OFFICE.id]: makeState(CHAR_OFFICE.id, LOC_OFFICE.id),
      [CHAR_VISITOR.id]: makeState(CHAR_VISITOR.id, LOC_STAGING.id, waitingPlan),
      [CHAR_SECRET.id]: makeState(CHAR_SECRET.id, LOC_SECRET.id),
      [CHAR_FAR.id]: makeState(CHAR_FAR.id, "loc_far"),
    },
    current_world_snapshot: {
      turn_id: "turn_0",
      world_timestamp: "2026-12-15 10:00",
      active_location_id: LOC_HALL.id,
      scene_flags: [],
      edge_block_overrides: {},
      revealed_edge_ids: [],
      parties: [],
    },
    current_character_state: makeState(CHAR_LOCAL.id, LOC_HALL.id),
    ...overrides,
  };
}

describe("threshold interactions UI, composer proximity mentions & codex sync", () => {
  it("collects only visible effectively-blocked knock targets and excludes unrevealed secrets & unlocked shortcuts", () => {
    const bundle = makeBundle();
    const targets = collectBlockedKnockTargets(bundle);
    expect(targets.map((t) => t.locationId)).toEqual(["loc_office"]);

    // Key/item access makes the edge passable, removing it from /knock targets
    const keyBundle = makeBundle({
      current_persona_turn_state: {
        turn_id: "t1",
        equipped: [
          {
            id: "item_key",
            name: "Captain Keycard",
            note: "Opens Office",
            flags: [],
            is_secret: false,
            trigger_keywords: [],
            unlocks_links: [
              {
                from_location_id: LOC_HALL.id,
                to_location_id: LOC_OFFICE.id,
                bidirectional: true,
              },
            ],
          },
        ],
        inventory: [],
      },
    });
    expect(collectBlockedKnockTargets(keyBundle)).toEqual([]);

    // Branch unlock override also clears blocked target
    const unlockedBundle = makeBundle({
      current_world_snapshot: {
        ...bundle.current_world_snapshot,
        edge_block_overrides: { "loc_hall->loc_office": false },
      },
    });
    expect(collectBlockedKnockTargets(unlockedBundle)).toEqual([]);

    // GM Mode reveals secret blocked targets for knocking
    const gmBundle = makeBundle({
      campaign: {
        ...bundle.campaign,
        world_settings: { ...bundle.campaign.world_settings!, unlock_lore: true },
      },
    });
    expect(collectBlockedKnockTargets(gmBundle).map((t) => t.locationId)).toEqual([
      LOC_OFFICE.id,
      LOC_SECRET.id,
    ]);
  });

  it("offers adjacent threshold occupants & waiting visitors in @ picker even with remoteCommsEnabled=false while hiding secret & in-transit NPCs", () => {
    const bundle = makeBundle();
    const adjacentIds = collectAdjacentThresholdCharacterIds(bundle);
    expect(adjacentIds.has(CHAR_OFFICE.id)).toBe(true);
    expect(adjacentIds.has(CHAR_VISITOR.id)).toBe(true);
    expect(adjacentIds.has(CHAR_SECRET.id)).toBe(false);
    expect(adjacentIds.has(CHAR_FAR.id)).toBe(false);

    // Waiting visitor in secret unrevealed room is excluded; NPC-party waiting visitor in visible staging room is included;
    // in-transit NPC is excluded.
    const hiddenVisitor = makeState(CHAR_VISITOR.id, LOC_SECRET.id, {
      ...bundle.character_states![CHAR_VISITOR.id].movement_plan!,
    });
    const inTransitOffice: CharacterStateSnapshot = {
      ...bundle.character_states![CHAR_OFFICE.id],
      movement_plan: {
        ...bundle.character_states![CHAR_VISITOR.id].movement_plan!,
        status: "moving",
        blocked_target_location_id: null,
        in_transit: true,
      },
    };
    const gatedBundle = makeBundle({
      character_states: {
        ...bundle.character_states!,
        [CHAR_VISITOR.id]: hiddenVisitor,
        [CHAR_OFFICE.id]: inTransitOffice,
      },
      current_world_snapshot: {
        ...bundle.current_world_snapshot,
        parties: [
          {
            id: "npc_party_1",
            name: "Escort Squad",
            member_ids: [CHAR_FAR.id],
            leader_id: CHAR_FAR.id,
            formed_at_turn_id: "turn_0",
            location_id: LOC_STAGING.id,
            movement_plan: bundle.character_states![CHAR_VISITOR.id].movement_plan!,
          },
        ],
      },
    });
    const gatedAdj = collectAdjacentThresholdCharacterIds(gatedBundle);
    expect(gatedAdj.has(CHAR_VISITOR.id)).toBe(false);
    expect(gatedAdj.has(CHAR_OFFICE.id)).toBe(false);
    expect(gatedAdj.has(CHAR_FAR.id)).toBe(true);

    // Unmet world_bundled adjacent occupant stays eligible via isColocated: present || adjacentThresholdIds
    const bundledOffice: CharacterRecord = { ...CHAR_OFFICE, character_scope: "world_bundled" };
    expect(
      isBundledCharacterEligibleForRemoteMention({
        char: bundledOffice,
        isColocated: adjacentIds.has(bundledOffice.id),
        unlockLore: false,
        metCharacterIds: new Set(),
        activeParties: [],
        movementPlan: bundle.character_states?.[bundledOffice.id]?.movement_plan ?? null,
      })
    ).toBe(true);

    const allChars = [CHAR_LOCAL, CHAR_OFFICE, CHAR_VISITOR, CHAR_SECRET, CHAR_FAR];
    const picker = selectWhisperPickerCharacters(
      false,
      allChars,
      [CHAR_LOCAL],
      adjacentIds
    );
    expect(picker.map((c) => c.id)).toEqual([
      CHAR_LOCAL.id,
      CHAR_OFFICE.id,
      CHAR_VISITOR.id,
    ]);

    const decomposed = decomposeClientUserMessage(
      '@Elena Rostova: "Open up please." tap gently\n@Mina Park: "Far away line"',
      allChars,
      [CHAR_LOCAL.id],
      { allowRemote: false, thresholdCharacterIds: adjacentIds }
    );
    expect(decomposed.whispers).toHaveLength(1);
    expect(decomposed.whispers[0].character_id).toBe(CHAR_OFFICE.id);
    expect(decomposed.whispers[0].speech_parts).toEqual(["Open up please."]);
    expect(decomposed.public_text).toContain('@Mina Park: "Far away line"');
  });

  it("gates InspectorLocationCard Knock button strictly on effective blocked access", () => {
    const bundle = makeBundle();
    const officeNb = makeNeighbor("edge_office", LOC_OFFICE, { isBlocked: true });
    const renderCard = (b: CampaignStateBundle, nb: typeof officeNb) =>
      renderToStaticMarkup(
        <InspectorLocationCard
          bundle={b}
          activeLoc={LOC_HALL}
          pendingLocationOverrideId={null}
          selectedLocId={LOC_OFFICE.id}
          setSelectedLocId={vi.fn()}
          selectedLocation={LOC_OFFICE}
          selectedNeighbor={nb}
          immediateNeighbors={[nb]}
          miniMapCenter={{ x: 100, y: 100 }}
          miniMapCoords={{
            [LOC_HALL.id]: { x: 100, y: 100 },
            [LOC_OFFICE.id]: { x: 160, y: 100, slot: "E" },
          }}
          miniDynamicPortalIds={new Set()}
          containerMap={new Map()}
          activeBreadcrumbChain={[]}
          showExits={true}
          setShowExits={vi.fn()}
          isOverriding={false}
          handleOverrideClick={vi.fn(async () => {})}
          handleOpenFullMap={vi.fn()}
          onKnockExit={vi.fn()}
        />
      );

    const blockedHtml = renderCard(bundle, officeNb);
    expect(blockedHtml).toContain("inspector-preview-knock-btn");
    expect(blockedHtml).toContain("Knock on Captain Office");

    const openNb = makeNeighbor("edge_office", LOC_OFFICE, { isBlocked: false });
    const openHtml = renderCard(bundle, openNb);
    expect(openHtml).not.toContain("inspector-preview-knock-btn");

    const branchUnlockedHtml = renderCard(
      makeBundle({
        current_world_snapshot: {
          ...bundle.current_world_snapshot,
          edge_block_overrides: { "loc_hall->loc_office": false },
        },
      }),
      officeNb
    );
    expect(branchUnlockedHtml).not.toContain("inspector-preview-knock-btn");

    // Negative Inspector gates: unrevealed secret edge, missing handler, active override
    const secretNb = makeNeighbor("edge_secret", LOC_SECRET, { isBlocked: true, isSecret: true });
    expect(renderCard(bundle, secretNb)).not.toContain("inspector-preview-knock-btn");
    const overridingHtml = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={bundle}
        activeLoc={LOC_HALL}
        pendingLocationOverrideId={null}
        selectedLocId={LOC_OFFICE.id}
        setSelectedLocId={vi.fn()}
        selectedLocation={LOC_OFFICE}
        selectedNeighbor={officeNb}
        immediateNeighbors={[officeNb]}
        miniMapCenter={{ x: 100, y: 100 }}
        miniMapCoords={{
          [LOC_HALL.id]: { x: 100, y: 100 },
          [LOC_OFFICE.id]: { x: 160, y: 100, slot: "E" },
        }}
        miniDynamicPortalIds={new Set()}
        containerMap={new Map()}
        activeBreadcrumbChain={[]}
        showExits={true}
        setShowExits={vi.fn()}
        isOverriding={true}
        handleOverrideClick={vi.fn(async () => {})}
        handleOpenFullMap={vi.fn()}
        onKnockExit={undefined}
      />
    );
    expect(overridingHtml).not.toContain("inspector-preview-knock-btn");
  });

  it("renders Threshold badges, door_decision label, allowRemote whisper bubbles, and waiting/knocked telemetry", () => {
    const bundle = makeBundle();
    const turn: TurnNodeRecord = {
      id: "turn_threshold_1",
      campaign_id: "camp_1",
      parent_turn_id: "turn_root",
      depth_index: 1,
      actor_id: CHAR_LOCAL.id,
      user_message: '@Elena Rostova: "Let me in, Elena."',
      raw_prose: "Elena unlocks the latch from inside.",
      recalled_items: [],
      world_snapshot: bundle.current_world_snapshot,
      character_state: bundle.current_character_state!,
      cognition: {
        recall: "Corridor voice",
        feeling: "Guarded",
        feeling_tone: "guarded",
        feeling_intensity: "moderate",
        valence: -0.1,
        arousal: 0.4,
        want: "Let the player inside briefly",
        plan: "Slide open the heavy latch.",
        door_decision: "admit_once",
      },
      cognitions: {
        [CHAR_OFFICE.id]: {
          recall: "Corridor voice",
          feeling: "Guarded",
          feeling_tone: "guarded",
          feeling_intensity: "moderate",
          valence: -0.1,
          arousal: 0.4,
          want: "Let the player inside briefly",
          plan: "Slide open the heavy latch.",
          door_decision: "admit_once",
        },
      },
      cognition_character_names: {
        [CHAR_OFFICE.id]: CHAR_OFFICE.name,
      },
      pre_turn: {
        user_sentiment: "urgent",
        subtext_interpretation: "Knocking at the office door.",
        mentioned_entities: [CHAR_OFFICE.name],
        memory_search_queries: ["office door"],
        spatial_intent: "stay",
        dice_mode: "auto",
        mechanics_check: {
          requires_roll: false,
          action_description: "",
          skill_or_approach: "Persuasion",
          difficulty_class: 12,
          relevant_modifier: 2,
        },
        active_speaker_id: CHAR_LOCAL.id,
        speaker_order: [CHAR_OFFICE.id],
        character_rolls: {
          [CHAR_OFFICE.id]: {
            character_id: CHAR_OFFICE.id,
            character_name: CHAR_OFFICE.name,
            d20_raw: 14,
            modifier: 2,
            total: 16,
            difficulty_class: 12,
            skill_or_approach: "Persuasion",
            outcome_tier: "Clean Success",
            action_description: "Appeal through the door",
            narrative_directive: "Keep tension grounded",
            plan_directive: "Admit briefly.",
            check_role: "active_attempt",
          },
        },
        threshold_target_location_id: LOC_OFFICE.id,
        threshold_contact_mode: "mention",
        threshold_target_character_ids: [CHAR_OFFICE.id],
      },
      post_turn: {
        elapsed_minutes: 2,
        transition_type: "stay",
        new_world_timestamp: "2026-12-15 10:02",
        scene_flags_updated: [],
        scene_flags_removed: [],
        character_deltas: {
          [CHAR_OFFICE.id]: {
            mood_label: "Wary",
            valence_delta: 0.05,
            arousal_delta: 0,
            affect_tone: "uneasy",
            stance_updates: {},
            items_equipped: [],
            items_unequipped: [],
            items_obtained: [],
            items_removed: [],
            location_transition: "stay_here",
            new_memories: [
              {
                character_id: CHAR_OFFICE.id,
                title: "Threshold Knock",
                content: "Admitted Alex through the office door.",
                keywords: ["threshold"],
                significance: "revelation",
                emotional_weight: 0.5,
              },
            ],
          },
        },
        character_names: { [CHAR_OFFICE.id]: CHAR_OFFICE.name },
        party_event_delta: {
          invite_outcomes: [],
          formed_party_ids: [],
          updated_party_ids: [],
          disbanded_party_ids: [],
          departed_member_ids: [],
          stayed_behind_ids: [],
          followed_player_ids: [],
          movement_events: [
            {
              kind: "knocked_at_threshold",
              unit_kind: "solo",
              unit_id: CHAR_VISITOR.id,
              unit_name: CHAR_VISITOR.name,
              from_location_id: LOC_OFFICE.id,
              to_location_id: LOC_HALL.id,
              note: "Kaelen Vance knocked outside Corridor 2B.",
            },
          ],
          notes: [],
        },
      },
      created_at: "2026-12-15T10:02:00Z",
    };

    const p3: Phase3TurnProgress = {
      dispatchMode: "sequential",
      orderedCharacterIds: [CHAR_OFFICE.id],
      agents: {
        [CHAR_OFFICE.id]: {
          characterId: CHAR_OFFICE.id,
          characterName: CHAR_OFFICE.name,
          role: "threshold",
          status: "completed",
          cognition: turn.cognitions![CHAR_OFFICE.id],
        },
      },
      isComplete: true,
    };
    const liveStream: LiveStreamState = {
      userMessage: turn.user_message,
      recalledItems: [],
      cognitionRaw: "",
      cognitionParsed: null,
      phaseStatus: "Streaming...",
      isSolo: true,
      proseText: "",
      preTurn: turn.pre_turn,
    };
    const liveHtml = renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          ...liveStream,
          userMessage: `${turn.user_message}\n@Mina Park: "Should stay plain"`,
        }}
        bundle={bundle}
        character={null}
        allCampaignCharacters={[CHAR_LOCAL, CHAR_OFFICE, CHAR_FAR]}
        presentCharacterIds={[]}
        phase3Progress={p3}
      />
    );
    expect(liveHtml).toContain('class="mention-badge-threshold">Threshold</span>');
    expect(liveHtml).toContain('class="whisper-target-chip">@Elena Rostova</span>');
    expect(liveHtml).toContain('class="mention-badge-threshold"');
    expect(liveHtml).toContain("Let me in, Elena.");
    expect(liveHtml).not.toContain('class="whisper-target-chip">@Mina Park</span>');

    const cardHtml = renderToStaticMarkup(
      <ProvidersProvider>
        <TurnCard
          turn={{
            ...turn,
            user_message: `${turn.user_message}\n@Mina Park: "Should stay plain"`,
          }}
          turnIdx={1}
          bundle={bundle}
          character={null}
          allCampaignCharacters={[CHAR_LOCAL, CHAR_OFFICE, CHAR_FAR]}
          presentCharacterIds={[]}
          siblings={[turn]}
          isBusy={false}
          isDeletingTurn={false}
          isEditingThisTurn={false}
          hasActiveEditingTurn={false}
          hasDeleteLastHandler={false}
          cogOpen={true}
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
        />
      </ProvidersProvider>
    );
    expect(cardHtml).toContain('class="mention-badge-threshold">Threshold</span>');
    expect(cardHtml).toContain("user-whisper-card");
    expect(cardHtml).toContain('class="whisper-target-chip">@Elena Rostova</span>');
    expect(cardHtml).not.toContain('class="whisper-target-chip">@Mina Park</span>');
    expect(cardHtml).toContain("Door: Admit Once");
    expect(cardHtml).toContain("Kaelen Vance knocked outside Corridor 2B.");
    expect(cardHtml).toContain("Let me in, Elena.");

    // Swipe/replay preserves thresholdTargetLocationId for knock turns
    const knockReplay = buildReplayTurnOptions({
      ...turn,
      pre_turn: { ...turn.pre_turn!, threshold_contact_mode: "knock" },
    });
    expect(knockReplay.thresholdTargetLocationId).toBe(LOC_OFFICE.id);
    const mentionReplay = buildReplayTurnOptions(turn);
    expect(mentionReplay.thresholdTargetLocationId).toBeUndefined();

    const drawerHtml = renderToStaticMarkup(
      <TurnCognitionDrawer
        turn={turn}
        bundle={bundle}
        character={null}
        isSoloTurn={true}
        cogOpen={true}
        selectedCharId={CHAR_OFFICE.id}
        showRetained={false}
        onToggleCognition={vi.fn()}
        onSelectCognitionChar={vi.fn()}
        onToggleRetained={vi.fn()}
      />
    );
    expect(drawerHtml).toContain("Door: Admit Once");

    const preBadgesHtml = renderToStaticMarkup(
      <TurnPreTurnBadges
        turn={turn}
        bundle={bundle}
        character={null}
        isRoot={false}
        isNarratorTurn={false}
        isSoloTurn={true}
        memOpen={false}
        onToggleMemories={vi.fn()}
      />
    );
    expect(preBadgesHtml).toContain('class="mention-badge-threshold"');

    const pills = computeAgentPillSpecs(turn, bundle, {});
    expect(pills.find((p) => p.agentKey === CHAR_OFFICE.id)?.channel).toBe("threshold");

    const footerHtml = renderToStaticMarkup(
      <ProvidersProvider>
        <TurnFooterBar
          turn={turn}
          bundle={bundle}
          siblings={[turn]}
          isRoot={false}
          isLastTurn={true}
          isBusy={false}
          isDeletingTurn={false}
          isEditingThisTurn={false}
          hasActiveEditingTurn={false}
          hasDeleteLastHandler={false}
          hasDescendants={false}
          isChapterBoundaryLocked={false}
          confirmDelete={false}
          setConfirmDelete={vi.fn()}
          phase4ProgressByTurn={{}}
          effectiveModelPopoverOpen={false}
          effectiveSwipePopoverOpen={false}
          onToggleModelPopover={vi.fn()}
          onCloseModelPopover={vi.fn()}
          onToggleSwipePopover={vi.fn()}
          onCloseSwipePopover={vi.fn()}
          onCheckoutTurn={vi.fn()}
          onStartEdit={vi.fn()}
          onCancelEdit={vi.fn()}
          onSwipeRegenerate={vi.fn()}
          onDeleteLast={vi.fn()}
          onOpenAgentModal={vi.fn()}
        />
      </ProvidersProvider>
    );
    expect(footerHtml).toContain("Kaelen Vance knocked outside Corridor 2B.");

    const charModalHtml = renderToStaticMarkup(
      <CharacterChangesModalView
        target={{ turnId: turn.id, agentKey: CHAR_OFFICE.id }}
        bundle={bundle}
        turn={turn}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="char-modal"
        onClose={vi.fn()}
      />
    );
    expect(charModalHtml).toContain('class="mention-badge-threshold">Threshold</span>');

    const clerkModalHtml = renderToStaticMarkup(
      <ClerkChangesModalView
        target={{ turnId: turn.id, agentKey: "clerk" }}
        bundle={bundle}
        turn={turn}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="clerk-modal"
        onClose={vi.fn()}
      />
    );
    expect(clerkModalHtml).toContain("Kaelen Vance knocked outside Corridor 2B.");
    expect(getThresholdKnockEventsFromTurn(turn.post_turn)).toHaveLength(1);
  });

  it("renders waiting_at_threshold status across movementHelpers, RouteStopsTable & mechanicsCatalog", () => {
    const waitingPlan: MovementPlan = {
      mode: "manual",
      target_location_ids: [LOC_OFFICE.id],
      target_index: 0,
      status: "waiting_at_threshold",
      blocked_target_location_id: LOC_OFFICE.id,
      route_stops: [{ location_id: LOC_OFFICE.id, linger_minutes: 0 }],
      appointments: [],
      routine_entries: [],
      waypoints: [],
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      loop: false,
      in_transit: false,
      known_secret_links: [],
      bypass_blocked_links: [],
    };
    const label = formatTransitStatusLabel(waitingPlan, {
      [LOC_OFFICE.id]: LOC_OFFICE.name,
    });
    expect(label).toBe("Waiting at Captain Office");
    expect(
      formatTransitStatusLabel(
        waitingPlan,
        { [LOC_OFFICE.id]: LOC_OFFICE.name },
        new Set([LOC_HALL.id])
      )
    ).toBe("Waiting at threshold");

    const tableHtml = renderToStaticMarkup(
      <RouteStopsTable
        unitLabel={CHAR_VISITOR.name}
        stops={[{ location_id: LOC_OFFICE.id, linger_minutes: 0 }]}
        existingPlan={waitingPlan}
        currentLocationId={LOC_HALL.id}
        locations={[LOC_HALL, LOC_OFFICE]}
        edges={[]}
        unlockLore={false}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        unitSpeedModifier={1}
        loop={false}
        isLocked={false}
        hasRoutineFallback={false}
        onChangeStops={vi.fn()}
        onToggleLoop={vi.fn()}
        onClearRoute={vi.fn()}
        onPickMultiStops={vi.fn()}
        onPickSingleStop={vi.fn()}
      />
    );
    expect(tableHtml).toContain("Waiting at threshold");

    const catalogText = JSON.stringify(MECHANICS_ARTICLES);
    expect(catalogText).toContain("/knock");
    expect(catalogText).toContain("Threshold Contact (Locked Doors)");
    expect(catalogText).toContain("Wait visitor interruption");
    expect(catalogText).toContain("admit_once");
  });
});
