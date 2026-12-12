import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  TurnNodeRecord,
  WorldStateSnapshot,
} from "../../types";
import { decomposeClientUserMessage } from "../../utils/mentions";
import { CharacterMentionPicker } from "../CharacterMentionPicker";
import { ChatComposer } from "../chat/ChatComposer";
import { renderUserMessageBubble } from "../chat/chatHelpers";
import { LiveStreamingTurnCard } from "../chat/LiveStreamingTurnCard";
import { ProseGuidancePill } from "../chat/ProseGuidancePill";
import { SlashHelpTray } from "../chat/SlashHelpTray";
import { TurnCard } from "../chat/TurnCard";

const LOC_HUB: LocationNode = {
  id: "loc-hub",
  world_id: "w-1",
  name: "Docking Bay 4",
  summary: "Quiet landing bay",
  description: "Fluorescent tubes hum above wet plating.",
  environmental_tags: [],
  is_starting_location: true,
  lore_nodes: [],
  props: [],
};

const CHAR_YULIA: CharacterRecord = {
  id: "char_yulia",
  version: 1,
  world_id: "w-1",
  name: "Yulia Halim",
  tagline: "Signal courier",
  physical_appearance: "Leather coat",
  core_persona: "Watchful",
  communication_style: ["Terse"],
  quirks_flaws: ["Guarded"],
  moral_code: ["Honor contracts"],
  baseline_psyche: {
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.6,
    core_drive: "Protect crew",
    core_fear: "Exposure",
    default_want: "Exit clean",
    default_plan: "Watch perimeter",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "Keep moving.",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

function makeTurn(overrides: Partial<TurnNodeRecord> = {}): TurnNodeRecord {
  const ws: WorldStateSnapshot = {
    turn_id: "t-1",
    world_timestamp: "Day 1, 20:05",
    active_location_id: LOC_HUB.id,
    scene_flags: [],
    campaign_elapsed_minutes: 5,
    visited_location_ids: [LOC_HUB.id],
    parties: [],
  };
  const cs: CharacterStateSnapshot = {
    turn_id: "t-1",
    character_id: CHAR_YULIA.id,
    current_location_id: LOC_HUB.id,
    mood_label: "Alert",
    valence: 0.1,
    arousal: 0.6,
    active_want: "Exit clean",
    active_plan: "Watch perimeter",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  return {
    id: "t-1",
    campaign_id: "camp-1",
    parent_turn_id: "t-0",
    depth_index: 1,
    user_message: "I scan the catwalk.",
    actor_id: CHAR_YULIA.id,
    raw_prose: "Yulia checks the sightlines.",
    cognition: {
      recall: "Bay 4",
      feeling: "Alert",
      want: "Exit clean",
      plan: "Watch perimeter",
      valence: 0.1,
      arousal: 0.6,
    },
    pre_turn: {
      user_sentiment: "focused",
      subtext_interpretation: "scanning",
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
      active_speaker_id: CHAR_YULIA.id,
      speaker_order: [CHAR_YULIA.id],
      prose_guidance: "Avoid repeating neon metaphors.",
    },
    world_snapshot: ws,
    character_state: cs,
    character_states: { [CHAR_YULIA.id]: cs },
    recalled_items: [],
    telemetry: null,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeBundle(turn: TurnNodeRecord): CampaignStateBundle {
  return {
    campaign: {
      id: "camp-1",
      name: "Test Campaign",
      world_id: "w-1",
      character_id: CHAR_YULIA.id,
      participant_character_ids: [CHAR_YULIA.id],
      active_leaf_turn_id: turn.id,
      world_settings: {
        describe_on_first_visit: true,
        unlock_lore: false,
        auto_spawn_props_on_search_crit: false,
        auto_extract_party_routines: false,
        narrative_voice: "first_person",
        routing_mode: "auto",
      },
      created_at: "2026-01-01T00:00:00Z",
    },
    character_records: { [CHAR_YULIA.id]: CHAR_YULIA },
    present_character_ids: [CHAR_YULIA.id],
    active_location: LOC_HUB,
    neighbor_locations: [],
    visible_locations: [LOC_HUB],
    current_world_snapshot: turn.world_snapshot,
    current_character_state: turn.character_state!,
    active_branch_turns: [turn],
    all_turn_nodes: [turn],
    character_states: turn.character_states,
    episodic_chunks: [],
    chapters: [],
    world_lore_nodes: [],
  };
}

describe("@narrator prose guidance UI SSR", () => {
  it("renders @narrator pinned in CharacterMentionPicker even in solo 0-character rooms, and excludes it in party modes", () => {
    const soloHtml = renderToStaticMarkup(
      <CharacterMentionPicker
        isOpen
        filterText=""
        characters={[]}
        presentCharacterIds={[]}
        selectedIndex={0}
        mode="whisper"
        onSelect={vi.fn()}
        onSelectNarrator={vi.fn()}
        onClose={vi.fn()}
      />
    );
    expect(soloHtml).toContain("mention-picker-item--narrator");
    expect(soloHtml).toContain("@narrator");
    expect(soloHtml).toContain("Prose Guidance · Ephemeral");

    const postSlashHtml = renderToStaticMarkup(
      <CharacterMentionPicker
        isOpen
        filterText="nar"
        characters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        selectedIndex={0}
        mode="narrator_only"
        onSelect={vi.fn()}
        onSelectNarrator={vi.fn()}
        onClose={vi.fn()}
      />
    );
    expect(postSlashHtml).toContain("Prose Guidance");
    expect(postSlashHtml).toContain("@narrator");
    expect(postSlashHtml).not.toContain("@Yulia Halim");

    const partyHtml = renderToStaticMarkup(
      <CharacterMentionPicker
        isOpen
        filterText=""
        characters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        selectedIndex={0}
        mode="party_invite"
        onSelect={vi.fn()}
        onSelectNarrator={vi.fn()}
        onClose={vi.fn()}
      />
    );
    expect(partyHtml).not.toContain("mention-picker-item--narrator");
    expect(partyHtml).toContain("@Yulia Halim");
  });

  it("renders whisper-only mention strip plus collapsed Prose Guidance bar in ChatComposer and documents @narrator in SlashHelpTray", () => {
    const decomposed = decomposeClientUserMessage(
      "@Yulia Halim: \"Watch the hatch.\"\nI check the terminal.",
      [CHAR_YULIA],
      [CHAR_YULIA.id]
    );
    const composerHtml = renderToStaticMarkup(
      <ChatComposer
        composerBarRef={{ current: null }}
        narratorBtnRef={{ current: null }}
        exitsBtnRef={{ current: null }}
        textareaRef={{ current: null }}
        character={CHAR_YULIA}
        editingTurn={null}
        activeTray="none"
        setActiveTray={vi.fn()}
        activePopover="none"
        setActivePopover={vi.fn()}
        customDirectiveText=""
        setCustomDirectiveText={vi.fn()}
        presentCharacters={[CHAR_YULIA]}
        allCampaignCharacters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        stagedChoices={{}}
        activeChoiceCharId={CHAR_YULIA.id}
        setActiveChoiceCharId={vi.fn()}
        activeCharRecord={CHAR_YULIA}
        totalStagedOptionsCount={0}
        diceMode="auto"
        setDiceMode={vi.fn()}
        diceOverride=""
        setDiceOverride={vi.fn()}
        hasActiveGates={false}
        choicePreview={null}
        choiceSlashWarning={null}
        partySlashWarning={null}
        decomposedInput={decomposed}
        mentionPickerOpen={false}
        setMentionPickerOpen={vi.fn()}
        mentionQuery=""
        mentionSelectedIndex={0}
        setMentionSelectedIndex={vi.fn()}
        filteredMentionCharacters={[CHAR_YULIA]}
        proseGuidance={{
          entries: [{ id: "pg_1", text: "Keep dialogue crisp." }],
          nonEmptyCount: 1,
          firstEntryPreview: "Keep dialogue crisp.",
          totalChars: 20,
          isPulsing: false,
          notice: null,
          onExpand: vi.fn(),
          onOpenForNewEntry: vi.fn(),
          onCollapse: vi.fn(),
          onAddEntry: vi.fn(),
          onUpdateEntry: vi.fn(),
          onRemoveEntry: vi.fn(),
          onClearAll: vi.fn(),
          onStageInlineLine: vi.fn(() => "added" as const),
          onDismissNotice: vi.fn(),
        }}
        inputText={'@Yulia Halim: "Watch the hatch."\nI check the terminal.'}
        setInputText={vi.fn()}
        isBusy={false}
        magicWand={{
          status: "idle",
          error: null,
          canEnrich: false,
          canRevert: false,
          isDirtyAfterApply: false,
          triggerEnrich: vi.fn(),
          cancelEnrich: vi.fn(),
          revert: vi.fn(),
          dismissUndo: vi.fn(),
          reset: vi.fn(),
        }}
        activeLocationName={LOC_HUB.name}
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
    expect(composerHtml).toContain("Targeted Whispers:");
    expect(composerHtml).not.toContain("composer-mention-chip--narrator");
    expect(composerHtml).toContain("prose-guidance-collapsed-bar");
    expect(composerHtml).toContain("Prose Guidance");
    expect(composerHtml).toContain("Keep dialogue crisp.");

    const helpHtml = renderToStaticMarkup(
      <SlashHelpTray
        availabilityContext={{
          presentCharacterCount: 1,
          eligiblePartyInviteCount: 1,
          inPlayerParty: false,
          isEditingTurn: false,
        }}
        onInsertCommand={vi.fn()}
        onClose={vi.fn()}
      />
    );
    expect(helpHtml).toContain("@narrator: &lt;guidance&gt;");
  });

  it("renders ProseGuidancePill collapsed/expanded and attaches cleanly to TurnCard and LiveStreamingTurnCard", () => {
    const collapsedHtml = renderToStaticMarkup(
      <ProseGuidancePill guidance="Avoid repeating neon metaphors." />
    );
    expect(collapsedHtml).toContain("prose-guidance-pill");
    expect(collapsedHtml).toContain('aria-expanded="false"');
    expect(collapsedHtml).not.toContain("Avoid repeating neon metaphors.");

    const expandedHtml = renderToStaticMarkup(
      <ProseGuidancePill guidance="Avoid repeating neon metaphors." defaultExpanded />
    );
    expect(expandedHtml).toContain('aria-expanded="true"');
    expect(expandedHtml).toContain("prose-guidance-body");
    expect(expandedHtml).toContain("Avoid repeating neon metaphors.");

    const turn = makeTurn();
    const bundle = makeBundle(turn);
    const turnCardHtml = renderToStaticMarkup(
      <TurnCard
        turn={turn}
        turnIdx={1}
        bundle={bundle}
        character={CHAR_YULIA}
        allCampaignCharacters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        siblings={[turn]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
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
    expect(turnCardHtml).toContain("I scan the catwalk.");
    expect(turnCardHtml).toContain("prose-guidance-pill");

    const liveHtml = renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          userMessage: "I scan the catwalk.\n@narrator: Keep prose concise.",
          proseGuidance: "Keep prose concise.",
          preTurn: null,
          recalledItems: [],
          cognitionRaw: "",
          cognitionParsed: null,
          proseText: "",
          phaseStatus: "Phase 4: Streaming...",
        }}
        bundle={bundle}
        character={CHAR_YULIA}
        allCampaignCharacters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        phase3Progress={null}
      />
    );
    expect(liveHtml).toContain("I scan the catwalk.");
    expect(liveHtml).not.toContain("@narrator: Keep prose concise.");
    expect(liveHtml).toContain("prose-guidance-pill");

    // Empty userMessage + proseGuidance (e.g. staged /choice + @narrator:) must not render an empty user-bubble
    const choicesOnlyLiveHtml = renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          userMessage: "",
          proseGuidance: "Keep pacing brisk.",
          preTurn: null,
          recalledItems: [],
          cognitionRaw: "",
          cognitionParsed: null,
          proseText: "",
          phaseStatus: "Phase 4: Streaming...",
        }}
        bundle={bundle}
        character={CHAR_YULIA}
        allCampaignCharacters={[CHAR_YULIA]}
        presentCharacterIds={[CHAR_YULIA.id]}
        phase3Progress={null}
      />
    );
    expect(choicesOnlyLiveHtml).not.toContain('class="user-bubble"');
    expect(choicesOnlyLiveHtml).toContain("prose-guidance-pill");

    // renderUserMessageBubble omits empty bubble when input had only @narrator: lines
    expect(
      renderUserMessageBubble("@narrator: Be brief.", [CHAR_YULIA], [CHAR_YULIA.id])
    ).toBeNull();
  });
});
