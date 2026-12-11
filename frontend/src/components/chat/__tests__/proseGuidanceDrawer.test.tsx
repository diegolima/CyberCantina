import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { CharacterRecord } from "../../../types";
import { PROSE_GUIDANCE_MAX_CHARS } from "../../../utils/mentions";
import { createProseGuidanceEntry } from "../../../utils/proseGuidance";
import {
  ProseGuidanceCollapsedBar,
  ProseGuidanceDrawer,
} from "../ProseGuidanceDrawer";
import { ComposerDrawers } from "../composer/ComposerDrawers";
import { ComposerFooterControls } from "../composer/ComposerFooterControls";
import { ComposerInputArea } from "../composer/ComposerInputArea";
import useChatStageEffectsSource from "../hooks/useChatStageEffects.ts?raw";
import useProseGuidanceStateSource from "../hooks/useProseGuidanceState.ts?raw";
import chatStageSource from "../../ChatStage.tsx?raw";

const CHAR_MIRA: CharacterRecord = {
  id: "char_mira",
  version: 1,
  world_id: "w_1",
  name: "Mira Chen",
  tagline: "Dock mechanic",
  physical_appearance: "Grease-stained coveralls",
  core_persona: "Practical",
  communication_style: ["Direct"],
  quirks_flaws: ["Impatient"],
  moral_code: ["Keep promises"],
  baseline_psyche: {
    mood_label: "Focused",
    valence: 0,
    arousal: 0.4,
    core_drive: "Fix the rig",
    core_fear: "System failure",
    default_want: "Test the valve",
    default_plan: "Inspect seals",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "Hand me the wrench.",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

describe("ProseGuidanceCollapsedBar & ProseGuidanceDrawer SSR", () => {
  it("hides collapsed bar when count is 0 and renders count, 1-entry preview, budget, and pulse when staged", () => {
    const emptyHtml = renderToStaticMarkup(
      <ProseGuidanceCollapsedBar
        nonEmptyCount={0}
        firstEntryPreview={null}
        totalChars={0}
        onExpand={vi.fn()}
        onClearAll={vi.fn()}
      />
    );
    expect(emptyHtml).toBe("");

    const singleHtml = renderToStaticMarkup(
      <ProseGuidanceCollapsedBar
        nonEmptyCount={1}
        firstEntryPreview="Avoid repeating breath cues."
        totalChars={28}
        isPulsing
        onExpand={vi.fn()}
        onClearAll={vi.fn()}
      />
    );
    expect(singleHtml).toContain("prose-guidance-collapsed-bar--pulse");
    expect(singleHtml).toContain("Prose Guidance");
    expect(singleHtml).toContain(">1<");
    expect(singleHtml).toContain("Avoid repeating breath cues.");
    expect(singleHtml).toContain(`28/${PROSE_GUIDANCE_MAX_CHARS}`);
    // Non-nested sibling buttons: trigger button closes before clear button opens
    const triggerCloseIdx = singleHtml.indexOf("</button>");
    const clearBtnIdx = singleHtml.indexOf("prose-guidance-collapsed-clear");
    expect(triggerCloseIdx).toBeGreaterThan(-1);
    expect(clearBtnIdx).toBeGreaterThan(triggerCloseIdx);

    const multiHtml = renderToStaticMarkup(
      <ProseGuidanceCollapsedBar
        nonEmptyCount={3}
        firstEntryPreview={null}
        totalChars={120}
        onExpand={vi.fn()}
        onClearAll={vi.fn()}
      />
    );
    expect(multiHtml).toContain(">3<");
    expect(multiHtml).not.toContain("prose-guidance-collapsed-preview");

    const limitBarHtml = renderToStaticMarkup(
      <ProseGuidanceCollapsedBar
        nonEmptyCount={2}
        firstEntryPreview={null}
        totalChars={PROSE_GUIDANCE_MAX_CHARS}
        onExpand={vi.fn()}
        onClearAll={vi.fn()}
      />
    );
    expect(limitBarHtml).toContain("prose-guidance-budget-pill--limit");
  });

  it("renders ProseGuidanceDrawer editable rows, budget, cap state, and ephemerality note", () => {
    const entries = [
      createProseGuidanceEntry("Keep imagery concrete."),
      createProseGuidanceEntry("Vary sentence openers."),
    ];
    const html = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={entries}
        totalChars={45}
        notice="Prose guidance is capped at 1000 characters."
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
        onOpenMechanicsHelp={vi.fn()}
      />
    );
    expect(html).toContain("Prose Guidance (Next Turn Only)");
    expect(html).toContain(`45 / ${PROSE_GUIDANCE_MAX_CHARS}`);
    expect(html).toContain("Keep imagery concrete.");
    expect(html).toContain("Vary sentence openers.");
    expect(html).toContain("Clear All");
    expect(html).toContain("Add guidance");
    expect(html).toContain("Applies to next turn only");
    expect(html).toContain("Prose guidance is capped at 1000 characters.");

    // At 999 chars (1 char left, insufficient for '\n' + 1 char), + Add guidance must be disabled
    const nearCapHtml = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={[
          createProseGuidanceEntry("x".repeat(PROSE_GUIDANCE_MAX_CHARS - 1)),
        ]}
        totalChars={PROSE_GUIDANCE_MAX_CHARS - 1}
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
      />
    );
    expect(nearCapHtml).toMatch(/class="btn prose-guidance-add-btn" disabled=""/);

    const emptyDrawerHtml = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={[]}
        totalChars={0}
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
      />
    );
    expect(emptyDrawerHtml).not.toContain("Clear All");
    expect(emptyDrawerHtml).not.toContain("prose-guidance-rows");
  });

  it("wires collapsed bar vs expanded drawer in ComposerDrawers and hides both in GM mode", () => {
    const proseGuidance = {
      entries: [createProseGuidanceEntry("Keep pacing brisk.")],
      nonEmptyCount: 1,
      firstEntryPreview: "Keep pacing brisk.",
      totalChars: 18,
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
    };

    const baseProps = {
      isGmActive: false,
      editingTurn: null,
      setActiveTray: vi.fn(),
      customDirectiveText: "",
      setCustomDirectiveText: vi.fn(),
      isBusy: false,
      handleInvokeNarrator: vi.fn(),
      handleSendCustomDirective: vi.fn(),
      presentCharacters: [CHAR_MIRA],
      stagedChoices: {},
      activeChoiceCharId: CHAR_MIRA.id,
      setActiveChoiceCharId: vi.fn(),
      activeCharRecord: CHAR_MIRA,
      totalStagedOptionsCount: 0,
      diceMode: "auto" as const,
      choicePreview: null,
      handleClearAllChoices: vi.fn(),
      handleClearCharChoices: vi.fn(),
      handleSetDC: vi.fn(),
      handleAddOption: vi.fn(),
      handleUpdateOption: vi.fn(),
      handleRemoveOption: vi.fn(),
      effectiveSlashAvailability: {
        presentCharacterCount: 1,
        eligiblePartyInviteCount: 1,
        inPlayerParty: false,
        isEditingTurn: false,
      },
      proseGuidance,
    };

    const collapsedDrawerHtml = renderToStaticMarkup(
      <ComposerDrawers {...baseProps} activeTray="none" />
    );
    expect(collapsedDrawerHtml).toContain("prose-guidance-collapsed-bar");
    expect(collapsedDrawerHtml).not.toContain("prose-guidance-drawer-box");

    const expandedDrawerHtml = renderToStaticMarkup(
      <ComposerDrawers {...baseProps} activeTray="prose_guidance" />
    );
    expect(expandedDrawerHtml).toContain("prose-guidance-drawer-box");
    expect(expandedDrawerHtml).not.toContain("prose-guidance-collapsed-bar");

    const gmHiddenHtml = renderToStaticMarkup(
      <ComposerDrawers {...baseProps} isGmActive activeTray="none" />
    );
    expect(gmHiddenHtml).toBe("");

    // Mutual exclusion: activeTray="choices" renders DirectorChoicesDrawer + collapsed bar (never ProseGuidanceDrawer)
    const choicesWithCollapsedHtml = renderToStaticMarkup(
      <ComposerDrawers {...baseProps} activeTray="choices" />
    );
    expect(choicesWithCollapsedHtml).toContain("choices-drawer-box");
    expect(choicesWithCollapsedHtml).toContain("prose-guidance-collapsed-bar");
    expect(choicesWithCollapsedHtml).not.toContain("prose-guidance-drawer-box");
  });

  it("renders Prose Guidance (Next Turn)… item in Narrator popover and keeps whisper-only strip in ComposerInputArea", () => {
    const footerHtml = renderToStaticMarkup(
      <ComposerFooterControls
        isGmActive={false}
        narratorBtnRef={{ current: null }}
        exitsBtnRef={{ current: null }}
        activePopover="narrator"
        setActivePopover={vi.fn()}
        activeTray="none"
        setActiveTray={vi.fn()}
        handleInvokeNarrator={vi.fn()}
        searchCooldownRemaining={0}
        isGmMode={false}
        isBusy={false}
        editingTurn={null}
        neighborLocations={[]}
        handleQuickExit={vi.fn()}
        presentCharacters={[CHAR_MIRA]}
        totalStagedOptionsCount={0}
        showRouteControls={false}
        routeMenuOpen={false}
        setRouteMenuOpen={vi.fn()}
        campaignRoutingMode="auto"
        enabledRoutingRules={[]}
        diceMode="auto"
        setDiceMode={vi.fn()}
        diceOverride=""
        setDiceOverride={vi.fn()}
        hasActiveGates={false}
        handleCancelEdit={vi.fn()}
        isStreaming={false}
        isPhase4Running={false}
        slashHardError={null}
        partySlashWarning={null}
        inputText=""
        activeSlash={null}
        onOpenProseGuidance={vi.fn()}
      />
    );
    expect(footerHtml).toContain("composer-flyout-divider");
    expect(footerHtml).toContain("Prose Guidance (Next Turn)…");

    const baseInputProps = {
      textareaRef: { current: null },
      isGmActive: false,
      hasWhispers: false,
      decomposedInput: {
        raw_message: "",
        public_text: "",
        whispers: [],
        whispers_by_character_id: {},
        remote_whispers: [],
        prose_guidance: null,
        narrator_lines: [],
      },
      handleRemoveMentionChip: vi.fn(),
      mentionPickerOpen: false,
      setMentionPickerOpen: vi.fn(),
      mentionQuery: "",
      mentionMode: "whisper" as const,
      allCampaignCharacters: [CHAR_MIRA],
      presentCharacterIds: [CHAR_MIRA.id],
      mentionSelectedIndex: 0,
      setMentionSelectedIndex: vi.fn(),
      effectiveMentionItems: [],
      handleSelectMention: vi.fn(),
      handleSelectNarratorFallback: vi.fn(),
      slashPickerOpen: false,
      slashPickerStage: "command" as const,
      slashPickerItems: [],
      slashSelectedIndex: 0,
      activeSlashSpec: null,
      activeSlash: null,
      slashSyntaxHint: null,
      effectiveSlashAvailability: {
        presentCharacterCount: 1,
        eligiblePartyInviteCount: 1,
        inPlayerParty: false,
        isEditingTurn: false,
      },
      editingTurn: null,
      totalStagedOptionsCount: 0,
      presentCharactersCount: 1,
      characterName: CHAR_MIRA.name,
      inputText: "",
      setInputText: vi.fn(),
      checkAndTriggerMention: vi.fn(),
      activeTray: "none" as const,
      setActiveTray: vi.fn(),
      handleCancelEdit: vi.fn(),
      handleSend: vi.fn(),
      magicWand: {
        status: "idle" as const,
        error: null,
        canEnrich: false,
        canRevert: false,
        isDirtyAfterApply: false,
        triggerEnrich: vi.fn(),
        cancelEnrich: vi.fn(),
        revert: vi.fn(),
        dismissUndo: vi.fn(),
        reset: vi.fn(),
      },
      slashHardError: null,
      partySlashWarning: null,
      choiceSlashWarning: null,
    };

    const inputHtml = renderToStaticMarkup(
      <ComposerInputArea {...baseInputProps} />
    );
    expect(inputHtml).not.toContain("composer-mention-chips-strip");

    const noticeProseGuidance = {
      entries: [],
      nonEmptyCount: 0,
      firstEntryPreview: null,
      totalChars: 0,
      isPulsing: false,
      notice: "Prose guidance is capped at 1000 characters.",
      onExpand: vi.fn(),
      onOpenForNewEntry: vi.fn(),
      onCollapse: vi.fn(),
      onAddEntry: vi.fn(),
      onUpdateEntry: vi.fn(),
      onRemoveEntry: vi.fn(),
      onClearAll: vi.fn(),
      onStageInlineLine: vi.fn(() => "limit_reached" as const),
      onDismissNotice: vi.fn(),
    };

    const noticeCollapsedHtml = renderToStaticMarkup(
      <ComposerInputArea
        {...baseInputProps}
        activeTray="none"
        proseGuidance={noticeProseGuidance}
      />
    );
    expect(noticeCollapsedHtml).toContain("prose-guidance-notice");

    const noticeExpandedHtml = renderToStaticMarkup(
      <ComposerInputArea
        {...baseInputProps}
        activeTray="prose_guidance"
        proseGuidance={noticeProseGuidance}
      />
    );
    expect(noticeExpandedHtml).not.toContain("prose-guidance-notice");
  });

  it("keeps clearAll referentially stable across activeTray changes to prevent branch-reset wipe", () => {
    expect(useProseGuidanceStateSource).toContain(
      'setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev))'
    );
    expect(useChatStageEffectsSource).toContain("clearProseGuidanceRef.current()");
    expect(useChatStageEffectsSource).not.toMatch(
      /\[[^\]]*clearProseGuidance[^\]]*\]/
    );
    // Ensure non-snoozing clearAll stays distinct from user-initiated clearAllByUser
    expect(useProseGuidanceStateSource).toContain("onClearAll: clearAllByUser");

    const autoDrawerHtml = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={[
          {
            id: "auto_mannerism:breath_exhale",
            text: "Vary physical beats.",
            source: "auto",
            diagnosticHintId: "mannerism:breath_exhale",
            triggerReason: "3 of last 5 turns",
          },
        ]}
        totalChars={20}
        autoModeEnabled={true}
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
        onToggleAutoMode={vi.fn()}
        onOpenProseVariety={vi.fn()}
      />
    );
    expect(autoDrawerHtml).toContain("Auto: On");
    expect(autoDrawerHtml).toContain("Prose Variety");
    expect(autoDrawerHtml).toContain("prose-guidance-auto-badge");
    expect(autoDrawerHtml).toContain("Snooze this pattern for 10 turns");

    const pausedEditDrawerHtml = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={[]}
        totalChars={0}
        autoModeEnabled={true}
        autoModePausedForEdit={true}
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
        onToggleAutoMode={vi.fn()}
        onOpenProseVariety={vi.fn()}
      />
    );
    expect(pausedEditDrawerHtml).toContain("Auto paused while editing");

    const unpausedEditDrawerHtml = renderToStaticMarkup(
      <ProseGuidanceDrawer
        entries={[]}
        totalChars={0}
        autoModeEnabled={true}
        autoModePausedForEdit={false}
        onAddEntry={vi.fn()}
        onUpdateEntry={vi.fn()}
        onRemoveEntry={vi.fn()}
        onClearAll={vi.fn()}
        onCollapse={vi.fn()}
        onToggleAutoMode={vi.fn()}
        onOpenProseVariety={vi.fn()}
      />
    );
    expect(unpausedEditDrawerHtml).not.toContain("Auto paused while editing");

    // Verify ChatStage suspends Auto entries while editingTurn is active, and clearAllByUser gates snoozing on visibleAutoEntriesRef
    expect(chatStageSource).toContain(
      "autoEntries: editingTurn ? [] : proseVarietyAuto.autoEntries"
    );
    expect(useProseGuidanceStateSource).toMatch(
      /const activeAutos = visibleAutoEntriesRef\.current[\s\S]*?if \(activeAutos\.length > 0\) \{\s*onSnoozeAutoHints\?\.\(activeAutos\);\s*\}/
    );
    expect(useProseGuidanceStateSource).toMatch(
      /source:\s*"manual"[\s\S]*?scopedActorIds:\s*undefined/
    );
  });
});
