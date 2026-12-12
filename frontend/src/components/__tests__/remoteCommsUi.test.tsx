import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  Phase3TurnProgress,
  TurnNodeRecord,
  WorldGlobalRules,
} from "../../types";
import {
  MAX_REMOTE_COMMS_TARGETS_PER_TURN,
  buildMentionPickerItems,
  decomposeClientUserMessage,
  selectWhisperPickerCharacters,
} from "../../utils/mentions";
import { ProvidersProvider } from "../providers/ProvidersContext";
import { LiveStreamingTurnCard } from "../chat/LiveStreamingTurnCard";
import { renderUserMessageBubble, type LiveStreamState } from "../chat/chatHelpers";
import { TurnCognitionDrawer } from "../chat/turnCard/TurnCognitionDrawer";
import { TurnPreTurnBadges } from "../chat/turnCard/TurnPreTurnBadges";
import { TurnFooterBar } from "../chat/turnCard/TurnFooterBar";
import { computeAgentPillSpecs, getOrderedTurnRolls } from "../chat/turnCard/turnCardHelpers";
import { CharacterChangesModalView } from "../inspector/agentChanges/CharacterChangesModalView";
import { WorldInspectorSettingsTab } from "../world/inspector/WorldInspectorSettingsTab";
import { MECHANICS_ARTICLES } from "../world/mechanics/mechanicsCatalog";

const LOC_HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w_1",
  name: "Dockside Cantina",
  summary: "Neon dive.",
  description: "Rain on glass.",
  environmental_tags: [],
  is_starting_location: true,
  lore_nodes: [],
  ui_x: 0,
  ui_y: 0,
  is_visited: true,
};

function makeChar(id: string, name: string): CharacterRecord {
  return {
    id,
    version: 1,
    world_id: "w_1",
    name,
    tagline: `${name} tagline`,
    physical_appearance: "Jacket",
    core_persona: "Sharp",
    communication_style: ["concise"],
    quirks_flaws: [],
    moral_code: [],
    baseline_psyche: {
      mood_label: "composed",
      valence: 0,
      arousal: 0.2,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Monitor comms",
      default_plan: "Wait",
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
    created_at: "2026-12-11T00:00:00Z",
  };
}

const CHAR_LOCAL = makeChar("char_kira", "Kira Vance");
const CHAR_REMOTE = makeChar("char_nyx", "Nyx Holloway");
const CHAR_EXTRA_1 = makeChar("char_jax", "Jax Mercer");
const CHAR_EXTRA_2 = makeChar("char_rhea", "Rhea Sol");
const CHAR_EXTRA_3 = makeChar("char_orin", "Orin Vale");

function makeState(charId: string, locId: string): CharacterStateSnapshot {
  return {
    turn_id: "turn_1",
    character_id: charId,
    valence: 0.1,
    arousal: 0.3,
    mood_label: "Alert",
    active_want: "Hold the line",
    active_plan: "Confirm over radio",
    equipped: [],
    inventory: [],
    current_location_id: locId,
    relationship_notes: {},
    arc_objective: null,
  };
}

function makeBundle(overrides: Partial<CampaignStateBundle> = {}): CampaignStateBundle {
  return {
    campaign: {
      id: "camp_1",
      world_id: "w_1",
      character_id: CHAR_LOCAL.id,
      name: "Remote Test",
      created_at: "2026-12-11T00:00:00Z",
      world_settings: {
        describe_on_first_visit: true,
        auto_spawn_props_on_search_crit: false,
        auto_extract_party_routines: false,
        auto_extract_appointments: false,
        unlock_lore: false,
        remote_comms_enabled: true,
        remote_comms_medium: "encrypted commlink",
      },
    },
    active_location: LOC_HUB,
    visible_locations: [LOC_HUB],
    visible_edges: [],
    neighbor_locations: [],
    active_branch_turns: [],
    all_turn_nodes: [],
    episodic_chunks: [],
    character_records: {
      [CHAR_LOCAL.id]: CHAR_LOCAL,
      [CHAR_REMOTE.id]: CHAR_REMOTE,
    },
    present_character_ids: [],
    current_character_state: makeState(CHAR_LOCAL.id, "loc_hub"),
    character_states: {
      [CHAR_LOCAL.id]: makeState(CHAR_LOCAL.id, "loc_hub"),
      [CHAR_REMOTE.id]: makeState(CHAR_REMOTE.id, "loc_clinic"),
    },
    current_world_snapshot: {
      turn_id: "turn_1",
      world_timestamp: "2026-12-11 09:05",
      active_location_id: "loc_hub",
      scene_flags: [],
      parties: [],
    },
    ...overrides,
  };
}

function makeSoloRemoteTurn(): TurnNodeRecord {
  return {
    id: "turn_1",
    campaign_id: "camp_1",
    parent_turn_id: "turn_0",
    depth_index: 1,
    user_message: '@Nyx Holloway: "Status on the clinic gate?"',
    actor_id: "__solo__",
    raw_prose: '*Radio static breaks.* "Nyx Holloway: Clinic gate is locked down."',
    cognition: {
      recall: "",
      feeling: "Skipped",
      valence: 0,
      arousal: 0,
      want: "",
      plan: "",
      skipped: true,
    },
    cognitions: {
      [CHAR_REMOTE.id]: {
        recall: "",
        feeling: "Alert on encrypted commlink",
        valence: 0.1,
        arousal: 0.4,
        want: "Confirm clinic perimeter",
        plan: "Report gate status concisely.",
        skipped: false,
      },
    },
    cognition_character_names: { [CHAR_REMOTE.id]: CHAR_REMOTE.name },
    pre_turn: {
      user_sentiment: "urgent",
      subtext_interpretation: "Radio check-in.",
      mentioned_entities: ["Nyx Holloway"],
      memory_search_queries: ["clinic gate"],
      spatial_intent: "stay",
      remote_comms_character_ids: [CHAR_REMOTE.id],
      remote_comms_overflow_names: ["Orin Vale"],
      character_rolls: {
        [CHAR_REMOTE.id]: {
          character_id: CHAR_REMOTE.id,
          character_name: CHAR_REMOTE.name,
          d20_raw: 15,
          modifier: 2,
          total: 17,
          difficulty_class: 12,
          outcome_tier: "Clean Success",
          skill_or_approach: "Social / Persuasion",
          action_description: "Persuade Nyx to confirm lockdown",
          narrative_directive: "Clean confirmation.",
          plan_directive: "Confirm cleanly.",
          check_role: "active_attempt",
        },
      },
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "General",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      active_speaker_id: "__solo__",
      speaker_order: [],
    },
    post_turn: {
      elapsed_minutes: 3,
      transition_type: "stay",
      scene_flags_updated: [],
      character_names: { [CHAR_REMOTE.id]: CHAR_REMOTE.name },
      remote_comms_recaps: {
        [CHAR_REMOTE.id]: "Confirmed clinic perimeter lockdown over encrypted commlink.",
      },
      character_deltas: {
        [CHAR_REMOTE.id]: {
          mood_label: "Alert on encrypted commlink",
          valence_delta: 0,
          arousal_delta: 0,
          stance_updates: {},
          items_equipped: [],
          items_unequipped: [],
          items_obtained: [],
          items_removed: [],
          location_transition: "stay_here",
          remote_comms_recap: "Confirmed clinic perimeter lockdown over encrypted commlink.",
          new_memories: [],
        },
      },
    },
    world_snapshot: {
      turn_id: "turn_1",
      world_timestamp: "2026-12-11 09:05",
      active_location_id: "loc_hub",
      scene_flags: [],
      parties: [],
    },
    character_state: makeState(CHAR_LOCAL.id, "loc_clinic"),
    character_states: {
      [CHAR_LOCAL.id]: makeState(CHAR_LOCAL.id, "loc_clinic"),
      [CHAR_REMOTE.id]: makeState(CHAR_REMOTE.id, "loc_clinic"),
    },
    recalled_items: [],
    created_at: "2026-12-11T09:05:00Z",
  };
}

describe("remote_comms UI, composer mentions & mechanics catalog", () => {
  it("gates remote mentions via allowRemote and preserves picker gating wiring", () => {
    expect(MAX_REMOTE_COMMS_TARGETS_PER_TURN).toBe(3);
    const chars = [CHAR_LOCAL, CHAR_REMOTE, CHAR_EXTRA_1, CHAR_EXTRA_2, CHAR_EXTRA_3];
    const msg =
      '@Nyx Holloway: "One"\n@Jax Mercer: "Two"\n@Rhea Sol: "Three"\n@Orin Vale: "Four"';

    const disabled = decomposeClientUserMessage(msg, chars, [CHAR_LOCAL.id], {
      allowRemote: false,
    });
    expect(disabled.remote_whispers).toEqual([]);
    expect(disabled.public_text).toContain('@Nyx Holloway: "One"');

    const enabled = decomposeClientUserMessage(msg, chars, [CHAR_LOCAL.id], {
      allowRemote: true,
    });
    expect(enabled.remote_whispers).toHaveLength(4);

    // Whisper picker roster: off-site characters only when remote comms are enabled.
    const all = [CHAR_LOCAL, CHAR_REMOTE];
    const offPool = selectWhisperPickerCharacters(false, all, [CHAR_LOCAL]);
    const onPool = selectWhisperPickerCharacters(true, all, [CHAR_LOCAL]);
    const offIds = buildMentionPickerItems(offPool, "").map((it) =>
      it.kind === "character" ? it.character.id : it.kind
    );
    const onIds = buildMentionPickerItems(onPool, "").map((it) =>
      it.kind === "character" ? it.character.id : it.kind
    );
    expect(offIds).toContain(CHAR_LOCAL.id);
    expect(offIds).not.toContain(CHAR_REMOTE.id);
    expect(onIds).toEqual(expect.arrayContaining([CHAR_LOCAL.id, CHAR_REMOTE.id]));
  });

  it("renders off-site @lines as public text in the chat bubble when remote comms are disabled", () => {
    const msg = '@Kira Vance: "Stay close."\n@Nyx Holloway: "Meet me at the docks."';
    const localOnlyWhispers = [
      {
        character_id: CHAR_LOCAL.id,
        character_name: CHAR_LOCAL.name,
        target_scope: "local" as const,
        raw_lines: ['@Kira Vance: "Stay close."'],
        speech_parts: ["Stay close."],
        sensory_parts: [],
      },
    ];
    const disabledHtml = renderToStaticMarkup(
      <>
        {renderUserMessageBubble(
          msg,
          [CHAR_LOCAL, CHAR_REMOTE],
          [CHAR_LOCAL.id],
          localOnlyWhispers,
          { allowRemote: false }
        )}
      </>
    );
    expect(disabledHtml).toContain("Meet me at the docks.");
    expect(disabledHtml).not.toContain("mention-badge-remote");

    const enabledHtml = renderToStaticMarkup(
      <>{renderUserMessageBubble(msg, [CHAR_LOCAL, CHAR_REMOTE], [CHAR_LOCAL.id])}</>
    );
    expect(enabledHtml).toContain("mention-badge-remote");
  });

  it("renders remote_comms settings controls in WorldInspectorSettingsTab for world & campaign modes", () => {
    const baseRules: WorldGlobalRules = {
      genre: "Cyberpunk",
      tone: "Gritty",
      setting_overview: "Rainy district.",
      tech_or_magic_rules: "Low-bandwidth comms.",
      starting_timestamp: "2026-12-11 09:00",
      describe_on_first_visit: true,
      auto_spawn_props_on_search_crit: false,
      auto_extract_party_routines: false,
      remote_comms_enabled: false,
      remote_comms_medium: "brass speaking-tube",
    };
    const baseHtml = renderToStaticMarkup(
      <WorldInspectorSettingsTab
        activeTab="settings"
        isCampaignMode={false}
        isMutatingLocked={false}
        savingGmToggle={false}
        globalRules={baseRules}
        campaignDescribeFirstVisit={true}
        campaignAutoSpawnOnSearchCrit={false}
        campaignAutoExtractPartyRoutines={false}
        campaignUnlockLore={false}
        onChangeCampaignDescribeFirstVisit={vi.fn()}
        onChangeCampaignAutoSpawnOnSearchCrit={vi.fn()}
        onChangeCampaignAutoExtractPartyRoutines={vi.fn()}
        onChangeGlobalRules={vi.fn()}
        onToggleUnlockLore={vi.fn(async () => {})}
        onMarkDirty={vi.fn()}
        onOpenInternalMechanicsHelp={vi.fn()}
      />
    );
    expect(baseHtml).toContain("Remote Comms (@Character off-site calls)");
    expect(baseHtml).toContain('value="brass speaking-tube"');
    expect(baseHtml).toMatch(/id="world-remote-comms-medium"[^>]*class="field-input"/);
    expect(baseHtml).toMatch(/id="world-remote-comms-medium"[^>]*disabled=""/);

    const campHtml = renderToStaticMarkup(
      <WorldInspectorSettingsTab
        activeTab="settings"
        isCampaignMode={true}
        isMutatingLocked={false}
        savingGmToggle={false}
        globalRules={baseRules}
        campaignDescribeFirstVisit={true}
        campaignAutoSpawnOnSearchCrit={false}
        campaignAutoExtractPartyRoutines={false}
        campaignRemoteCommsEnabled={true}
        campaignRemoteCommsMedium="encrypted commlink"
        campaignUnlockLore={false}
        onChangeCampaignDescribeFirstVisit={vi.fn()}
        onChangeCampaignAutoSpawnOnSearchCrit={vi.fn()}
        onChangeCampaignAutoExtractPartyRoutines={vi.fn()}
        onChangeCampaignRemoteCommsEnabled={vi.fn()}
        onChangeCampaignRemoteCommsMedium={vi.fn()}
        onChangeGlobalRules={vi.fn()}
        onToggleUnlockLore={vi.fn(async () => {})}
        onMarkDirty={vi.fn()}
        onOpenInternalMechanicsHelp={vi.fn()}
      />
    );
    expect(campHtml).toContain('value="encrypted commlink"');
    expect(campHtml).not.toMatch(/id="world-remote-comms-medium"[^>]*disabled=""/);
  });

  it("renders solo-room live & committed remote cognition, social roll badge, and overflow notice", () => {
    const bundle = makeBundle();
    const turn = makeSoloRemoteTurn();
    const p3: Phase3TurnProgress = {
      dispatchMode: "sequential",
      orderedCharacterIds: [CHAR_REMOTE.id],
      agents: {
        [CHAR_REMOTE.id]: {
          characterId: CHAR_REMOTE.id,
          characterName: CHAR_REMOTE.name,
          role: "remote_comms",
          status: "completed",
          cognition: turn.cognitions![CHAR_REMOTE.id],
        },
      },
      isComplete: true,
    };
    const liveStream: LiveStreamState = {
      userMessage: turn.user_message,
      recalledItems: [],
      cognitionRaw: "",
      cognitionParsed: null,
      phaseStatus: "Generating prose...",
      isSolo: true,
      proseText: turn.raw_prose,
      preTurn: turn.pre_turn,
    };
    const liveHtml = renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={liveStream}
        bundle={bundle}
        character={CHAR_LOCAL}
        allCampaignCharacters={[CHAR_LOCAL, CHAR_REMOTE]}
        presentCharacterIds={[]}
        phase3Progress={p3}
      />
    );
    expect(liveHtml).toContain("Nyx Holloway");
    expect(liveHtml).toContain('class="mention-badge-remote">Remote</span>');
    expect(liveHtml).toContain("Remote cap (3): skipped Orin Vale");

    const drawerHtml = renderToStaticMarkup(
      <TurnCognitionDrawer
        turn={turn}
        bundle={bundle}
        character={CHAR_LOCAL}
        isSoloTurn={true}
        cogOpen={true}
        selectedCharId={CHAR_REMOTE.id}
        showRetained={false}
        onToggleCognition={vi.fn()}
        onSelectCognitionChar={vi.fn()}
        onToggleRetained={vi.fn()}
      />
    );
    expect(drawerHtml).toContain("Nyx Holloway");
    expect(drawerHtml).toContain('class="mention-badge-remote"');
    expect(drawerHtml).toContain("Confirm clinic perimeter");

    const preBadgesHtml = renderToStaticMarkup(
      <TurnPreTurnBadges
        turn={turn}
        bundle={bundle}
        character={CHAR_LOCAL}
        isRoot={false}
        isNarratorTurn={false}
        isSoloTurn={true}
        memOpen={false}
        onToggleMemories={vi.fn()}
      />
    );
    expect(preBadgesHtml).toContain("Social / Persuasion");
    expect(preBadgesHtml).toContain('class="mention-badge-remote"');
    expect(preBadgesHtml).toContain("Remote cap (3): skipped Orin Vale");
  });

  it("persists Remote Phase 5 pill badge, counts remote_comms_recap as non-noop, and renders recap modal", () => {
    const bundle = makeBundle();
    const turn = makeSoloRemoteTurn();
    const specs = computeAgentPillSpecs(turn, bundle, {});
    const nyxPill = specs.find((s) => s.agentKey === CHAR_REMOTE.id);
    expect(nyxPill).toBeDefined();
    expect(nyxPill?.channel).toBe("remote_comms");
    expect(nyxPill?.mutations).toBeGreaterThanOrEqual(1);
    expect(nyxPill?.isNoop).toBe(false);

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
    expect(footerHtml).toContain("Nyx Holloway");
    expect(footerHtml).toContain('class="mention-badge-remote"');
    expect(footerHtml).not.toContain("(no updates)");

    const modalHtml = renderToStaticMarkup(
      <CharacterChangesModalView
        target={{ turnId: turn.id, agentKey: CHAR_REMOTE.id }}
        bundle={bundle}
        turn={turn}
        parentTurn={null}
        isReconciled={true}
        progressAgent={undefined}
        dialogRef={{ current: null }}
        titleId="agent-modal-title"
        onClose={vi.fn()}
      />
    );
    expect(modalHtml).toContain('class="mention-badge-remote">Remote</span>');
    expect(modalHtml).toContain("Remote Comms Recap");
    expect(modalHtml).toContain("Confirmed clinic perimeter lockdown over encrypted commlink.");
  });

  it("keeps the solo player's own roll next to remote social rolls (live and committed)", () => {
    const base = makeSoloRemoteTurn();
    const remoteRoll = base.pre_turn.character_rolls![CHAR_REMOTE.id];
    const soloRoll = {
      ...remoteRoll,
      character_id: "__solo__",
      character_name: "Alex",
      skill_or_approach: "Search",
      action_description: "Search the dock office",
    };
    const turn: TurnNodeRecord = {
      ...base,
      pre_turn: { ...base.pre_turn, resolved_roll: soloRoll },
    };
    const ordered = getOrderedTurnRolls(turn);
    expect(ordered.map((r) => r.id)).toEqual(["__solo__", CHAR_REMOTE.id]);

    // Legacy/non-remote turns are unchanged: no duplicate when resolved_roll is not remote-paired.
    const legacyTurn: TurnNodeRecord = {
      ...turn,
      pre_turn: { ...turn.pre_turn, remote_comms_character_ids: [] },
    };
    expect(getOrderedTurnRolls(legacyTurn).map((r) => r.id)).toEqual([CHAR_REMOTE.id]);

    const liveHtml = renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          userMessage: turn.user_message,
          recalledItems: [],
          cognitionRaw: "",
          cognitionParsed: null,
          phaseStatus: "Generating prose...",
          isSolo: true,
          proseText: "",
          preTurn: turn.pre_turn,
        }}
        bundle={makeBundle()}
        character={CHAR_LOCAL}
        allCampaignCharacters={[CHAR_LOCAL, CHAR_REMOTE]}
        presentCharacterIds={[]}
        phase3Progress={null}
      />
    );
    expect(liveHtml).toContain("Search: d20(");
    expect(liveHtml).toContain("Social / Persuasion: d20(");
  });

  it("counts remote CARE tone shifts as non-noop without changing local pill semantics", () => {
    const bundle = makeBundle();
    const base = makeSoloRemoteTurn();
    const toneOnlyDelta = {
      ...base.post_turn!.character_deltas![CHAR_REMOTE.id],
      remote_comms_recap: null,
      affect_tone: "warm" as const,
    };
    const remoteTurn: TurnNodeRecord = {
      ...base,
      post_turn: {
        ...base.post_turn!,
        remote_comms_recaps: {},
        character_deltas: { [CHAR_REMOTE.id]: toneOnlyDelta },
      },
    };
    const remotePill = computeAgentPillSpecs(remoteTurn, bundle, {}).find(
      (s) => s.agentKey === CHAR_REMOTE.id
    );
    expect(remotePill?.isNoop).toBe(false);

    const localTurn: TurnNodeRecord = {
      ...remoteTurn,
      pre_turn: { ...remoteTurn.pre_turn, remote_comms_character_ids: [] },
    };
    const localPill = computeAgentPillSpecs(localTurn, bundle, {}).find(
      (s) => s.agentKey === CHAR_REMOTE.id
    );
    expect(localPill?.channel).toBe("local");
    expect(localPill?.isNoop).toBe(true);
  });

  it("keeps Game Mechanics articles aligned with shipped remote_comms rules", () => {
    const whispers = MECHANICS_ARTICLES.find((a) => a.id === "directing-whispers-privacy");
    const memory = MECHANICS_ARTICLES.find((a) => a.id === "memory-3-tier");
    const spatial = MECHANICS_ARTICLES.find((a) => a.id === "spatial-parties");
    expect(whispers).toBeDefined();
    expect(memory).toBeDefined();
    expect(spatial).toBeDefined();
    expect(JSON.stringify(whispers)).toContain("up to 3 remote comms targets");
    expect(JSON.stringify(whispers)).toContain("Comms Medium label");
    expect(JSON.stringify(memory).toLowerCase()).toContain("remote");
    expect(JSON.stringify(spatial).toLowerCase()).toContain("remote");
  });
});
