import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  ModelRoutingConfig,
  TurnNodeRecord,
  UserProfile,
  WorldRecord,
} from "../../../types";
import {
  buildMechanicsGuideFocusRequest,
  buildWorldInspectorModalKey,
  computeCampaignActiveCharacterIds,
  computeEffectiveActorModel,
  resolveLiveAssetFallback,
} from "../../../utils/appShellHelpers";
import { CampaignModalsHost } from "../../CampaignModalsHost";
import { ChatStage } from "../../ChatStage";
import { ChatComposer } from "../ChatComposer";
import {
  cycleNextDiceMode,
  formatRouteButtonLabel,
  getComposerPlaceholder,
  isComposerSendDisabled,
  isDiceOverrideInvalid,
} from "../composer/composerHelpers";
import {
  computeChoiceSlashWarning,
  computeTurnTreeMeta,
  formatCollapsedPresenceLabel,
  inferNarratorTurnOptions,
} from "../stage/chatStageHelpers";
import { TurnCard } from "../TurnCard";
import {
  computeAgentPillSpecs,
  getEnabledRetryRules,
  getOrderedTurnRolls,
} from "../turnCard/turnCardHelpers";
import worldInspectorStateSource from "../../world/inspector/useWorldInspectorState.ts?raw";

const WORLD: WorldRecord = {
  id: "w-decomp-1",
  name: "Station Nine",
  global_rules: {
    genre: "Sci-Fi",
    tone: "Noir",
    setting_overview: "Orbital ring.",
    tech_or_magic_rules: "Hard sci-fi",
    starting_timestamp: "2094-05-01 18:30",
  },
  containers: [],
  locations: [
    {
      id: "loc-dock",
      world_id: "w-decomp-1",
      name: "Docking Bay",
      summary: "Zero-g dock",
      description: "Frost clings to the airlock.",
      environmental_tags: [],
      is_starting_location: true,
      starting_message: "Airlock cycles.",
    },
  ],
  edges: [],
  lore_nodes: [],
  media: [],
  pending_deletion: false,
  created_at: "2026-01-01T00:00:00Z",
};

const CHAR: CharacterRecord = {
  id: "char-kael",
  world_id: "w-decomp-1",
  version: 1,
  name: "Kael",
  tagline: "Engineer",
  physical_appearance: "Grease-stained coveralls.",
  core_persona: "Calm under pressure.",
  communication_style: ["Terse"],
  quirks_flaws: ["Impatient"],
  moral_code: ["Never abandon crew"],
  baseline_psyche: {
    mood_label: "alert",
    valence: 0,
    arousal: 0.3,
    core_drive: "Fix systems",
    core_fear: "Decompression",
    default_want: "Inspect seals",
    default_plan: "Check pressure",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "Valves look steady.",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

const USER: UserProfile = {
  id: "user-1",
  username: "captain",
  display_name: "Captain",
  role: "admin",
  has_password: true,
  passkeys: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function makeTurn(overrides: Partial<TurnNodeRecord> = {}): TurnNodeRecord {
  return {
    id: "turn-1",
    campaign_id: "camp-1",
    parent_turn_id: "turn-0",
    depth_index: 1,
    user_message: "Check the airlock gauges.",
    actor_id: CHAR.id,
    raw_prose: "Kael taps the cracked pressure display.",
    cognition: {
      recall: "",
      feeling: "alert",
      valence: 0.1,
      arousal: 0.4,
      want: "Verify hull integrity",
      plan: "Tap sensor conduit",
      skipped: false,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      active_speaker_id: CHAR.id,
      speaker_order: [CHAR.id],
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      character_rolls: {
        [CHAR.id]: {
          character_id: CHAR.id,
          character_name: "Kael",
          action_description: "Check seals",
          skill_or_approach: "Engineering",
          d20_raw: 14,
          modifier: 2,
          total: 16,
          difficulty_class: 12,
          outcome_tier: "Clean Success",
          narrative_directive: "Pressure holds steady.",
          is_manual_override: false,
        },
      },
    },
    whispers: [],
    recalled_items: [],
    world_snapshot: {
      turn_id: "turn-1",
      active_location_id: "loc-dock",
      world_timestamp: "2094-05-01 18:35",
      scene_flags: [],
      parties: [],
    },
    character_state: {
      turn_id: "turn-1",
      character_id: CHAR.id,
      current_location_id: "loc-dock",
      mood_label: "alert",
      valence: 0.1,
      arousal: 0.4,
      active_want: "Verify hull",
      active_plan: "Read sensor",
      relationship_notes: {},
      equipped: [],
      inventory: [],
      unlocked_persona_keys: [],
      persona_knowledge_provenance: {},
    },
    character_states: {},
    post_turn: {
      elapsed_minutes: 5,
      transition_type: "stay",
      scene_flags_updated: [],
      notable_event_summary: "Updated sensor check",
      character_deltas: {
        [CHAR.id]: {} as any,
      },
    },
    telemetry: {
      overall_status: "healthy",
      total_prompt_tokens: 150,
      total_completion_tokens: 45,
      usage_source: "exact",
      phase5_pending: false,
      phases: {},
    },
    created_at: "2026-01-01T00:00:05Z",
    ...overrides,
  };
}

function makeBundle(turns: TurnNodeRecord[]): CampaignStateBundle {
  const leaf = turns[turns.length - 1];
  return {
    campaign: {
      id: "camp-1",
      name: "Airlock Sweep",
      world_id: WORLD.id,
      world_name: WORLD.name,
      character_id: CHAR.id,
      participant_character_ids: [CHAR.id],
      active_leaf_turn_id: leaf.id,
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: turns,
    all_turn_nodes: turns,
    current_world_snapshot: leaf.world_snapshot,
    current_character_state: leaf.character_state!,
    character_records: { [CHAR.id]: CHAR },
    active_location: WORLD.locations[0],
    neighbor_locations: [],
    visible_locations: WORLD.locations,
    visible_edges: [],
    episodic_chunks: [],
    present_character_ids: [CHAR.id],
  };
}

describe("Increment #3 UI & App Shell Decomposition Helpers", () => {
  it("turnCardHelpers derive retry rules, ordered rolls, and agent pills", () => {
    const turn = makeTurn();
    const bundle = makeBundle([turn]);
    const routing: ModelRoutingConfig = {
      enabled: true,
      classifier_profile: {
        provider_id: "p1",
        model: "clf",
        context_size: 4096,
        temperature: 0.2,
        max_tokens: 512,
        timeout_seconds: 30,
      },
      rules: [
        {
          id: "r1",
          name: "Combat",
          enabled: true,
          condition: "Combat scene",
          confidence_threshold: 0.7,
          fast_trigger_keywords: [],
          fast_trigger_narrative_modes: [],
          actor_profile: {
            provider_id: "p1",
            model: "big-model",
            context_size: 8192,
            temperature: 0.7,
            max_tokens: 1024,
            timeout_seconds: 60,
          },
          scope: "actor_only",
          cooldown_turns: 2,
          prompt_addendum: "",
          strict_no_primary_fallback: false,
        },
        {
          id: "r2",
          name: "Disabled",
          enabled: false,
          condition: "Never",
          confidence_threshold: 0.7,
          fast_trigger_keywords: [],
          fast_trigger_narrative_modes: [],
          actor_profile: {
            provider_id: "p1",
            model: "x",
            context_size: 4096,
            temperature: 0.7,
            max_tokens: 1024,
            timeout_seconds: 60,
          },
          scope: "actor_only",
          cooldown_turns: 0,
          prompt_addendum: "",
          strict_no_primary_fallback: false,
        },
      ],
    };

    expect(getEnabledRetryRules(routing).map((r) => r.id)).toEqual(["r1"]);
    const rolls = getOrderedTurnRolls(turn);
    expect(rolls).toHaveLength(1);
    expect(rolls[0].id).toBe(CHAR.id);

    const pills = computeAgentPillSpecs(turn, bundle, {});
    expect(pills.map((p) => p.agentKey)).toEqual(["clerk", CHAR.id]);
    expect(pills[0].isClerkPill).toBe(true);
    expect(pills[1].status).toBe("completed");
  });

  it("composerHelpers compute dice cycles, send disable state, and route labels", () => {
    expect(cycleNextDiceMode("auto", false)).toEqual({
      nextMode: "forced",
      clearOverride: false,
    });
    expect(cycleNextDiceMode("forced", true)).toEqual({
      nextMode: "auto",
      clearOverride: true,
    });
    expect(cycleNextDiceMode("forced", false)).toEqual({
      nextMode: "disabled",
      clearOverride: true,
    });

    expect(isDiceOverrideInvalid("forced", "25")).toBe(true);
    expect(isDiceOverrideInvalid("forced", "15")).toBe(false);
    expect(
      isComposerSendDisabled({
        isBusy: false,
        slashHardError: null,
        partySlashWarning: null,
        inputText: "",
        activeSlash: null,
        totalStagedOptionsCount: 0,
        diceMode: "auto",
        diceOverride: "",
      })
    ).toBe(true);

    expect(
      getComposerPlaceholder({
        hasActiveSlashSpec: false,
        slashSyntaxHint: null,
        editingTurn: null,
        totalStagedOptionsCount: 0,
        presentCharactersCount: 1,
        activeLocationName: "Dock",
        characterName: "Kael",
      })
    ).toContain("Kael");

    expect(
      formatRouteButtonLabel({
        nextTurnRouteOverride: "primary",
        campaignRoutingMode: "auto",
        pinnedRoutingRuleId: null,
        enabledRoutingRules: [],
      })
    ).toBe("Next: Primary");
  });

  it("chatStageHelpers infer narrator turns, wait durations, and tree metadata", () => {
    const narratorTurn = makeTurn({
      id: "turn-n",
      actor_id: "__narrator__",
      user_message: "[Advance the story: wait for 30 minutes]",
    });
    expect(inferNarratorTurnOptions(narratorTurn)).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: 30,
    });
    expect(
      inferNarratorTurnOptions(
        makeTurn({
          id: "turn-n-readable",
          actor_id: "__narrator__",
          user_message: "[Advance the story: wait for 1h 30m]",
        })
      )
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: 90,
    });
    expect(
      inferNarratorTurnOptions(
        makeTurn({
          id: "turn-n-until",
          actor_id: "__narrator__",
          user_message: "[Advance the story: wait until 08:00 (8h 45m)]",
        })
      )
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: 525,
    });
    expect(computeChoiceSlashWarning("/choice Kael: short")).toBeNull();
    expect(formatCollapsedPresenceLabel(0)).toBe("Alone");
    expect(formatCollapsedPresenceLabel(2)).toBe("2 here");

    const t1 = makeTurn({ id: "t1", parent_turn_id: null, depth_index: 1 });
    const t2 = makeTurn({ id: "t2", parent_turn_id: "t1", depth_index: 2 });
    const meta = computeTurnTreeMeta([t1, t2], "t1");
    expect(meta.activeLeafContinuationCount).toBe(1);
    expect(meta.siblingsByParent["ROOT"]).toHaveLength(1);
  });

  it("appShellHelpers build modal keys, mechanics requests, active characters, and live fallback assets", () => {
    expect(buildWorldInspectorModalKey("camp-1")).toBe("camp-1");
    expect(worldInspectorStateSource).toContain("prevInitialTabRef");
    expect(worldInspectorStateSource).toContain(
      'setActiveTab(initialTab === "lore" ? "codex" : initialTab);'
    );
    expect(buildMechanicsGuideFocusRequest("dice-modes", 7)).toEqual({
      kind: "mechanics",
      topicId: "dice-modes",
      returnTarget: null,
      nonce: 7,
    });
    const t1 = makeTurn();
    const bundle = makeBundle([t1]);
    const activeIds = computeCampaignActiveCharacterIds(bundle, [CHAR], CHAR);
    expect(activeIds.has(CHAR.id)).toBe(true);

    const pendingChar = { ...CHAR, pending_deletion: true };
    const replacementChar = { ...CHAR, id: "char-kael-v2", pending_deletion: false };
    expect(resolveLiveAssetFallback(pendingChar, [replacementChar])?.id).toBe(
      "char-kael-v2"
    );
    expect(computeEffectiveActorModel(null, null)).toBeNull();
  });
});

describe("Increment #3 SSR Parity Checks", () => {
  const ref = () => ({ current: null }) as any;

  it("renders decomposed TurnCard, ChatComposer (story & GM modes), ChatStage, and CampaignModalsHost without error", () => {
    const turn = makeTurn();
    const bundle = makeBundle([turn]);
    const magicWandStub: any = {
      isPending: false,
      isLoading: false,
      canEnrich: false,
      canUndo: false,
      canRedo: false,
      error: null,
      triggerEnrich: vi.fn(),
      undo: vi.fn(),
      redo: vi.fn(),
      reset: vi.fn(),
    };

    const cardHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnCard
        turn={turn}
        turnIdx={0}
        bundle={bundle}
        character={CHAR}
        allCampaignCharacters={[CHAR]}
        presentCharacterIds={[CHAR.id]}
        siblings={[turn]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={true}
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
    );
    expect(cardHtml).toContain("Check the airlock gauges.");
    expect(cardHtml).toContain("Kael taps the cracked pressure display.");

    const composerStoryHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatComposer
        composerBarRef={ref()}
        narratorBtnRef={ref()}
        exitsBtnRef={ref()}
        textareaRef={ref()}
        character={CHAR}
        editingTurn={null}
        activeTray="none"
        setActiveTray={vi.fn()}
        activePopover="none"
        setActivePopover={vi.fn()}
        customDirectiveText=""
        setCustomDirectiveText={vi.fn()}
        presentCharacters={[CHAR]}
        allCampaignCharacters={[CHAR]}
        presentCharacterIds={[CHAR.id]}
        stagedChoices={{}}
        activeChoiceCharId={CHAR.id}
        setActiveChoiceCharId={vi.fn()}
        activeCharRecord={CHAR}
        totalStagedOptionsCount={0}
        diceMode="auto"
        setDiceMode={vi.fn()}
        diceOverride=""
        setDiceOverride={vi.fn()}
        hasActiveGates={false}
        choicePreview={null}
        choiceSlashWarning={null}
        decomposedInput={{
          raw_message: "",
          public_text: "",
          whispers: [],
          whispers_by_character_id: {},
          remote_whispers: [],
          prose_guidance: null,
          narrator_lines: [],
        }}
        mentionPickerOpen={false}
        setMentionPickerOpen={vi.fn()}
        mentionQuery=""
        mentionSelectedIndex={0}
        setMentionSelectedIndex={vi.fn()}
        filteredMentionCharacters={[]}
        inputText=""
        setInputText={vi.fn()}
        isBusy={false}
        magicWand={magicWandStub}
        neighborLocations={[]}
        handleSelectMention={vi.fn()}
        handleRemoveMentionChip={vi.fn()}
        checkAndTriggerMention={vi.fn()}
        handleInvokeNarrator={vi.fn()}
        handleQuickExit={vi.fn()}
        handleSendCustomDirective={vi.fn()}
        handleClearAllChoices={vi.fn()}
        handleClearCharChoices={vi.fn()}
        handleSetDC={vi.fn()}
        handleAddOption={vi.fn()}
        handleUpdateOption={vi.fn()}
        handleRemoveOption={vi.fn()}
        handleCancelEdit={vi.fn()}
        handleSend={vi.fn()}
      />
    );
    expect(composerStoryHtml).toContain("composer-bar");
    expect(composerStoryHtml).toContain("Send");

    const stageHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatStage
        bundle={bundle}
        world={WORLD}
        character={CHAR}
        isStreaming={false}
        liveStream={null}
        streamError={null}
        onSendTurn={vi.fn()}
        onCheckoutTurn={vi.fn()}
      />
    );
    expect(stageHtml).toContain("Airlock Sweep");
    expect(stageHtml).toContain("turn-feed");

    const noopAsync = vi.fn(async () => {});
    const modalsHtml = ReactDOMServer.renderToStaticMarkup(
      <CampaignModalsHost
        bundle={bundle}
        setBundle={vi.fn()}
        campaignWorld={WORLD}
        setCampaignWorld={vi.fn()}
        campaignCharacter={CHAR}
        setCampaignCharacter={vi.fn()}
        campaignParticipants={[CHAR]}
        activeLeafTurn={turn}
        isCampaignMutatingLocked={false}
        catalog={{
          campaigns: [bundle.campaign],
          worlds: [WORLD],
          characters: [CHAR],
          personas: [],
          notes: [],
          activeWorld: WORLD,
          activeCharacter: CHAR,
          activePersona: null,
          inspectingCharacter: null,
          inspectingWorld: null,
          noteContextTags: [],
          deleteTarget: null,
          isDeleting: false,
          showCharWizard: false,
          wizardInitialDraft: null,
          wizardInitialPreassignedId: null,
          wizardInitialWorldDraft: null,
          wizardInitialMediaWarning: null,
          showWorldWizard: false,
          showNotesModal: false,
          notesModalInitialId: undefined,
          showPersonaModal: false,
          editingPersona: null,
          showNewCampaignModal: false,
          seedUpdateTarget: null,
          seedUpdateBusy: false,
          seedUpdateError: null,
          seedUpdateRevision: 0,
          setWorlds: vi.fn(),
          setCharacters: vi.fn(),
          setPersonas: vi.fn(),
          setCampaigns: vi.fn(),
          setActiveWorld: vi.fn(),
          setActiveCharacter: vi.fn(),
          setActivePersona: vi.fn(),
          setInspectingCharacter: vi.fn(),
          setInspectingWorld: vi.fn(),
          setDeleteTarget: vi.fn(),
          handleConfirmDelete: noopAsync,
          setShowCharWizard: vi.fn(),
          setWizardInitialDraft: vi.fn(),
          setWizardInitialPreassignedId: vi.fn(),
          setWizardInitialWorldDraft: vi.fn(),
          setWizardInitialMediaWarning: vi.fn(),
          setShowWorldWizard: vi.fn(),
          setShowNotesModal: vi.fn(),
          setNotesModalInitialId: vi.fn(),
          setShowPersonaModal: vi.fn(),
          setEditingPersona: vi.fn(),
          setShowNewCampaignModal: vi.fn(),
          setSeedUpdateTarget: vi.fn(),
          handleConfirmSeedUpdate: noopAsync,
          handleDismissSeedUpdate: noopAsync,
          handleSaveNote: vi.fn(async () => ({} as any)),
          handleDeleteNote: noopAsync,
          handleToggleNoteStar: noopAsync,
          handleSetDefaultPersona: vi.fn(),
          handleAddCampaignCharacter: noopAsync,
          handleRemoveLeafAddedCharacter: noopAsync,
        } as any}
        auth={{
          currentUser: USER,
          setCurrentUser: vi.fn(),
          singleUserMode: false,
          showProfileModal: false,
          setShowProfileModal: vi.fn(),
          profileInitialTab: "preferences",
          profileInitialSubTab: undefined,
          setProfileInitialSubTab: vi.fn(),
          profileInitialOpenWizard: false,
          setProfileInitialOpenWizard: vi.fn(),
          setProfileModels: vi.fn(),
          showAdminModal: false,
          setShowAdminModal: vi.fn(),
          adminInitialTab: "users",
          setAdminInitialTab: vi.fn(),
          adminInitialOpenWizard: false,
          setAdminInitialOpenWizard: vi.fn(),
          inactiveUserPurgeDays: null,
          appSettings: null,
          setAppSettings: vi.fn(),
          refreshAuthStatus: noopAsync,
          refreshHomeMessages: noopAsync,
          loadWorkspaceData: noopAsync,
          launchCreatedCampaign: vi.fn(),
          handleAccountDeleted: noopAsync,
        } as any}
        shellModals={{
          campaignWorldSheetTab: null,
          setCampaignWorldSheetTab: vi.fn(),
          codexFocusRequest: null,
          setCodexFocusRequest: vi.fn(),
          storyModalTab: null,
          setStoryModalTab: vi.fn(),
          storyInitialChapterId: null,
          setStoryInitialChapterId: vi.fn(),
          pendingChapterStream: null,
          setPendingChapterStream: vi.fn(),
          chapterCreateTargetTurnId: null,
          setChapterCreateTargetTurnId: vi.fn(),
          isPartyModalOpen: false,
          setIsPartyModalOpen: vi.fn(),
          isAddCharacterModalOpen: false,
          setIsAddCharacterModalOpen: vi.fn(),
          exportingCampaign: bundle.campaign,
          setExportingCampaign: vi.fn(),
          handleZoomToStoryTurn: vi.fn(),
          handleSwitchStoryTimeline: noopAsync,
          handleBranchFromStoryTurn: noopAsync,
          handleOpenMechanicsGuide: vi.fn(),
          setContextHealthRequest: vi.fn(),
        } as any}
        turnActions={{
          isStreaming: false,
          isPhase4Running: false,
          handleSendTurn: noopAsync,
          handleUpdateCampaignMajorEvent: noopAsync,
          handleDeleteCampaignMajorEvent: noopAsync,
          handleUpdateCampaignWorldSettings: noopAsync,
          handleSaveCampaignWorldLore: noopAsync,
          handleSaveCampaignLocationLore: noopAsync,
          handleSaveCampaignContainerLore: noopAsync,
          handleToggleCampaignLoreReveal: noopAsync,
          handleToggleCampaignEdgeReveal: noopAsync,
          handleSaveCampaignLocationProps: noopAsync,
          handleToggleCampaignPropReveal: noopAsync,
          handleTransferCampaignProp: noopAsync,
          handleSaveCampaignMap: noopAsync,
          handleToggleItemEquip: noopAsync,
          handleUpdateCampaignMemories: noopAsync,
          handleOverrideCharacterLocation: noopAsync,
          handleOverrideCharacterPhysicalState: noopAsync,
          handleOverrideCharacterObjective: noopAsync,
          handleOverridePlayerPhysicalState: noopAsync,
          handleCreateNpcParty: noopAsync,
          handleDisbandParty: noopAsync,
          handlePatchPartyMovementPlan: noopAsync,
          handlePatchCharacterMovementPlan: noopAsync,
        } as any}
        nav={{
          guardPrompt: null,
          confirmGuard: vi.fn(),
          cancelGuard: vi.fn(),
        } as any}
        pwa={{
          needRefresh: false,
          isUpdating: false,
          applyUpdate: vi.fn(),
          dismissUpdate: vi.fn(),
        } as any}
      />
    );
    expect(modalsHtml).toContain("Airlock Sweep");

    const composerGmHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatComposer
        composerBarRef={ref()}
        narratorBtnRef={ref()}
        exitsBtnRef={ref()}
        textareaRef={ref()}
        character={CHAR}
        editingTurn={null}
        activeTray="none"
        setActiveTray={vi.fn()}
        activePopover="none"
        setActivePopover={vi.fn()}
        customDirectiveText=""
        setCustomDirectiveText={vi.fn()}
        presentCharacters={[CHAR]}
        allCampaignCharacters={[CHAR]}
        presentCharacterIds={[CHAR.id]}
        stagedChoices={{}}
        activeChoiceCharId={CHAR.id}
        setActiveChoiceCharId={vi.fn()}
        activeCharRecord={CHAR}
        totalStagedOptionsCount={0}
        diceMode="auto"
        setDiceMode={vi.fn()}
        diceOverride=""
        setDiceOverride={vi.fn()}
        hasActiveGates={false}
        choicePreview={null}
        choiceSlashWarning={null}
        decomposedInput={{
          raw_message: "",
          public_text: "",
          whispers: [],
          whispers_by_character_id: {},
          remote_whispers: [],
          prose_guidance: null,
          narrator_lines: [],
        }}
        mentionPickerOpen={false}
        setMentionPickerOpen={vi.fn()}
        mentionQuery=""
        mentionSelectedIndex={0}
        setMentionSelectedIndex={vi.fn()}
        filteredMentionCharacters={[]}
        inputText=""
        setInputText={vi.fn()}
        isBusy={false}
        magicWand={magicWandStub}
        neighborLocations={[]}
        handleSelectMention={vi.fn()}
        handleRemoveMentionChip={vi.fn()}
        checkAndTriggerMention={vi.fn()}
        handleInvokeNarrator={vi.fn()}
        handleQuickExit={vi.fn()}
        handleSendCustomDirective={vi.fn()}
        handleClearAllChoices={vi.fn()}
        handleClearCharChoices={vi.fn()}
        handleSetDC={vi.fn()}
        handleAddOption={vi.fn()}
        handleUpdateOption={vi.fn()}
        handleRemoveOption={vi.fn()}
        handleCancelEdit={vi.fn()}
        handleSend={vi.fn()}
        gmMode={{
          isActive: true,
          isStreaming: false,
          isCampaignStreaming: false,
          draftText: "Where is the spare seal?",
          pinnedMentions: [],
          mentionTrigger: null,
          mentionPopoverOpen: false,
          mentionItems: [],
          mentionLoading: false,
          mentionSelectedIndex: 0,
          onHoverMentionIndex: vi.fn(),
          onDraftChange: vi.fn(),
          onDraftCursorChange: vi.fn(),
          onSelectMentionCategory: vi.fn(),
          onSelectMentionCandidate: vi.fn(),
          onPopCategoryToBrowse: () => false,
          onDismissMentionPopover: vi.fn(),
          onRemovePinnedMention: vi.fn(),
          onInsertAtTrigger: vi.fn(),
          onSend: vi.fn(),
          onStop: vi.fn(),
          onToggleOpen: vi.fn(),
          onMinimize: vi.fn(),
        }}
      />
    );
    expect(composerGmHtml).toContain("composer-bar--gm");
    expect(composerGmHtml).toContain("Ask GM");
    expect(composerGmHtml).toContain("Browse @");

    const codexModalsHtml = ReactDOMServer.renderToStaticMarkup(
      <CampaignModalsHost
        bundle={bundle}
        setBundle={vi.fn()}
        campaignWorld={WORLD}
        setCampaignWorld={vi.fn()}
        campaignCharacter={CHAR}
        setCampaignCharacter={vi.fn()}
        campaignParticipants={[CHAR]}
        activeLeafTurn={turn}
        isCampaignMutatingLocked={false}
        catalog={{
          campaigns: [bundle.campaign],
          worlds: [WORLD],
          characters: [CHAR],
          personas: [],
          notes: [],
          activeWorld: WORLD,
          activeCharacter: CHAR,
          activePersona: null,
          inspectingCharacter: null,
          inspectingWorld: null,
          noteContextTags: [],
          deleteTarget: null,
          isDeleting: false,
          showCharWizard: false,
          wizardInitialDraft: null,
          wizardInitialPreassignedId: null,
          wizardInitialWorldDraft: null,
          wizardInitialMediaWarning: null,
          showWorldWizard: false,
          showNotesModal: false,
          notesModalInitialId: undefined,
          showPersonaModal: false,
          editingPersona: null,
          showNewCampaignModal: false,
          seedUpdateTarget: null,
          seedUpdateBusy: false,
          seedUpdateError: null,
          seedUpdateRevision: 0,
          setWorlds: vi.fn(),
          setCharacters: vi.fn(),
          setPersonas: vi.fn(),
          setCampaigns: vi.fn(),
          setActiveWorld: vi.fn(),
          setActiveCharacter: vi.fn(),
          setActivePersona: vi.fn(),
          setInspectingCharacter: vi.fn(),
          setInspectingWorld: vi.fn(),
          setDeleteTarget: vi.fn(),
          handleConfirmDelete: noopAsync,
          setShowCharWizard: vi.fn(),
          setWizardInitialDraft: vi.fn(),
          setWizardInitialPreassignedId: vi.fn(),
          setWizardInitialWorldDraft: vi.fn(),
          setWizardInitialMediaWarning: vi.fn(),
          setShowWorldWizard: vi.fn(),
          setShowNotesModal: vi.fn(),
          setNotesModalInitialId: vi.fn(),
          setShowPersonaModal: vi.fn(),
          setEditingPersona: vi.fn(),
          setShowNewCampaignModal: vi.fn(),
          setSeedUpdateTarget: vi.fn(),
          handleConfirmSeedUpdate: noopAsync,
          handleDismissSeedUpdate: noopAsync,
          handleSaveNote: vi.fn(async () => ({} as any)),
          handleDeleteNote: noopAsync,
          handleToggleNoteStar: noopAsync,
          handleSetDefaultPersona: vi.fn(),
          handleAddCampaignCharacter: noopAsync,
          handleRemoveLeafAddedCharacter: noopAsync,
        } as any}
        auth={{
          currentUser: USER,
          setCurrentUser: vi.fn(),
          singleUserMode: false,
          showProfileModal: false,
          setShowProfileModal: vi.fn(),
          profileInitialTab: "preferences",
          profileInitialSubTab: undefined,
          setProfileInitialSubTab: vi.fn(),
          profileInitialOpenWizard: false,
          setProfileInitialOpenWizard: vi.fn(),
          setProfileModels: vi.fn(),
          showAdminModal: false,
          setShowAdminModal: vi.fn(),
          adminInitialTab: "users",
          setAdminInitialTab: vi.fn(),
          adminInitialOpenWizard: false,
          setAdminInitialOpenWizard: vi.fn(),
          inactiveUserPurgeDays: null,
          appSettings: null,
          setAppSettings: vi.fn(),
          refreshAuthStatus: noopAsync,
          refreshHomeMessages: noopAsync,
          loadWorkspaceData: noopAsync,
          launchCreatedCampaign: vi.fn(),
          handleAccountDeleted: noopAsync,
        } as any}
        shellModals={{
          campaignWorldSheetTab: "codex",
          setCampaignWorldSheetTab: vi.fn(),
          codexFocusRequest: buildMechanicsGuideFocusRequest("dice-modes", 1),
          setCodexFocusRequest: vi.fn(),
          storyModalTab: null,
          setStoryModalTab: vi.fn(),
          storyInitialChapterId: null,
          setStoryInitialChapterId: vi.fn(),
          pendingChapterStream: null,
          setPendingChapterStream: vi.fn(),
          chapterCreateTargetTurnId: null,
          setChapterCreateTargetTurnId: vi.fn(),
          isPartyModalOpen: false,
          setIsPartyModalOpen: vi.fn(),
          isAddCharacterModalOpen: false,
          setIsAddCharacterModalOpen: vi.fn(),
          exportingCampaign: null,
          setExportingCampaign: vi.fn(),
          handleZoomToStoryTurn: vi.fn(),
          handleSwitchStoryTimeline: noopAsync,
          handleBranchFromStoryTurn: noopAsync,
          handleOpenMechanicsGuide: vi.fn(),
          setContextHealthRequest: vi.fn(),
        } as any}
        turnActions={{
          isStreaming: false,
          isPhase4Running: false,
          handleSendTurn: noopAsync,
          handleUpdateCampaignMajorEvent: noopAsync,
          handleDeleteCampaignMajorEvent: noopAsync,
          handleUpdateCampaignWorldSettings: noopAsync,
          handleSaveCampaignWorldLore: noopAsync,
          handleSaveCampaignLocationLore: noopAsync,
          handleSaveCampaignContainerLore: noopAsync,
          handleToggleCampaignLoreReveal: noopAsync,
          handleToggleCampaignEdgeReveal: noopAsync,
          handleSaveCampaignLocationProps: noopAsync,
          handleToggleCampaignPropReveal: noopAsync,
          handleTransferCampaignProp: noopAsync,
          handleSaveCampaignMap: noopAsync,
          handleToggleItemEquip: noopAsync,
          handleUpdateCampaignMemories: noopAsync,
          handleOverrideCharacterLocation: noopAsync,
          handleOverrideCharacterPhysicalState: noopAsync,
          handleOverrideCharacterObjective: noopAsync,
          handleOverridePlayerPhysicalState: noopAsync,
          handleCreateNpcParty: noopAsync,
          handleDisbandParty: noopAsync,
          handlePatchPartyMovementPlan: noopAsync,
          handlePatchCharacterMovementPlan: noopAsync,
        } as any}
        nav={{
          guardPrompt: null,
          confirmGuard: vi.fn(),
          cancelGuard: vi.fn(),
        } as any}
        pwa={{
          needRefresh: false,
          isUpdating: false,
          applyUpdate: vi.fn(),
          dismissUpdate: vi.fn(),
        } as any}
      />
    );
    expect(codexModalsHtml).toContain("Station Nine");
    expect(codexModalsHtml).toContain("d20");
  });
});
