import { useEffect, useMemo, useState } from "react";
import type {
  ActiveSlashCommand,
  CampaignStateBundle,
  CharacterRecord,
  ComposerPopoverId,
  ComposerTrayId,
  TurnNodeRecord,
  WorldRecord,
} from "../../../types";
import {
  computeFastTravelReachabilityMap,
  resolveOriginFastTravelBlockReason,
} from "../../../utils/fastTravelRouting";
import {
  buildMentionPickerItems,
  decomposeClientUserMessage,
  extractClientNarratorGuidance,
  normalizeQuotes,
  selectWhisperPickerCharacters,
  type MentionPickerMode,
} from "../../../utils/mentions";
import { stripMentionTriggerLine } from "../../../utils/proseGuidance";
import {
  applyPartyMentionSelection,
  detectPartyMentionContext,
  isPartySlashCommand,
  parsePartySlashCommand,
} from "../../../utils/partyCommand";
import {
  getActiveParties,
  getCoLocatedPlayerPartyNpcs,
  getPlayerParty,
} from "../../../utils/partyHelpers";
import { resolveBundleDiscoveredState } from "../../../utils/actorIdentity";
import {
  detectSlashAutocompleteContext,
  findFirstEnabledIndex,
  formatActiveSlashCommand,
  getActiveSlashHint,
  getLocationSearchCooldownRemaining,
  getSlashCommandPrefix,
  tryPromoteSlashInput,
  validateSlashCommandInput,
  type SlashCommandAvailabilityContext,
  type SlashPickerItem,
} from "../../../utils/slashCommands";
import {
  collectAdjacentThresholdCharacterIds,
  collectBlockedKnockTargets,
} from "../../../utils/knockSlashHelpers";
import { computeChoiceSlashWarning } from "../stage/chatStageHelpers";
import { isBundledCharacterEligibleForRemoteMention } from "../../../utils/bundledCastVisibility";

export interface UseComposerSlashAndMentionsParams {
  bundle: CampaignStateBundle;
  world?: WorldRecord | null;
  pendingLocationOverrideId?: string | null;
  presentCharacters: CharacterRecord[];
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  editingTurn: TurnNodeRecord | null;
  inputText: string;
  setInputText: React.Dispatch<React.SetStateAction<string>>;
  activeSlash: ActiveSlashCommand | null;
  setActiveSlash: React.Dispatch<React.SetStateAction<ActiveSlashCommand | null>>;
  slashPickerDismissed: boolean;
  setSlashPickerDismissed: React.Dispatch<React.SetStateAction<boolean>>;
  setSlashSelectedIndex: React.Dispatch<React.SetStateAction<number>>;
  slashCursorPos: number;
  setSlashCursorPos: React.Dispatch<React.SetStateAction<number>>;
  submitSlashError: string | null;
  setSubmitSlashError: React.Dispatch<React.SetStateAction<string | null>>;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  setActivePopover: React.Dispatch<React.SetStateAction<ComposerPopoverId>>;
  textareaRef: React.RefObject<HTMLTextAreaElement | null>;
  onOpenProseGuidance?: () => void;
}

const EMPTY_SLASH_PICKER_ITEMS: SlashPickerItem[] = [];

export function useComposerSlashAndMentions({
  bundle,
  world = null,
  pendingLocationOverrideId,
  presentCharacters,
  allCampaignCharacters,
  presentCharacterIds,
  editingTurn,
  inputText,
  setInputText,
  activeSlash,
  setActiveSlash,
  slashPickerDismissed,
  setSlashPickerDismissed,
  setSlashSelectedIndex,
  slashCursorPos,
  setSlashCursorPos,
  submitSlashError,
  setSubmitSlashError,
  setActiveTray,
  setActivePopover,
  textareaRef,
  onOpenProseGuidance,
}: UseComposerSlashAndMentionsParams) {
  const [mentionPickerOpen, setMentionPickerOpen] = useState(false);
  const [mentionQuery, setMentionQuery] = useState("");
  const [mentionSelectedIndex, setMentionSelectedIndex] = useState(0);
  const [mentionMode, setMentionMode] = useState<MentionPickerMode>("whisper");
  const [mentionTriggerStart, setMentionTriggerStart] = useState<number | null>(
    null
  );
  const [mentionCandidates, setMentionCandidates] = useState<CharacterRecord[]>(
    []
  );

  const activeParties = getActiveParties(bundle);
  const playerParty = useMemo(() => getPlayerParty(activeParties, bundle.campaign), [activeParties, bundle.campaign]);
  const coLocatedPartyNpcs = useMemo(
    () => getCoLocatedPlayerPartyNpcs(activeParties, bundle.active_location.id, bundle.campaign),
    [activeParties, bundle.active_location.id, bundle.campaign]
  );
  const eligiblePartyInviteCount = useMemo(() => {
    const partyMemberIds = new Set(playerParty?.member_ids ?? []);
    return presentCharacterIds.filter((cid) => !partyMemberIds.has(cid)).length;
  }, [presentCharacterIds, playerParty]);

  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const activeBranchLeafTurn =
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1];
  const nextTurnDepth = (activeBranchLeafTurn?.depth_index ?? 0) + 1;
  const effectiveActiveLocationId =
    pendingLocationOverrideId ?? bundle.active_location.id;
  const searchCooldownRemaining = getLocationSearchCooldownRemaining(
    bundle.current_world_snapshot,
    effectiveActiveLocationId,
    nextTurnDepth,
    unlockLore
  );

  const travelUnavailableReason = useMemo(
    () =>
      resolveOriginFastTravelBlockReason({
        bundle,
        world,
        coLocatedPartyNpcIds: coLocatedPartyNpcs,
        isEditingTurn: Boolean(editingTurn),
      }),
    [bundle, world, coLocatedPartyNpcs, editingTurn]
  );

  const travelReachability = useMemo(
    () =>
      computeFastTravelReachabilityMap({
        bundle,
        world,
        coLocatedPartyNpcIds: coLocatedPartyNpcs,
      }),
    [bundle, world, coLocatedPartyNpcs]
  );

  const blockedKnockTargets = useMemo(
    () => collectBlockedKnockTargets(bundle),
    [bundle]
  );
  const adjacentThresholdIds = useMemo(
    () => collectAdjacentThresholdCharacterIds(bundle, blockedKnockTargets),
    [bundle, blockedKnockTargets]
  );

  const slashAvailabilityContext: SlashCommandAvailabilityContext = useMemo(
    () => ({
      presentCharacterCount: presentCharacters.length,
      eligiblePartyInviteCount,
      inPlayerParty: Boolean(playerParty),
      isEditingTurn: Boolean(editingTurn),
      searchCooldownRemaining,
      travelUnavailableReason,
      travelDestinations: world ? travelReachability.destinations : undefined,
      hasBlockedAdjacentExit: blockedKnockTargets.length > 0,
      knockTargets: blockedKnockTargets,
    }),
    [
      presentCharacters.length,
      eligiblePartyInviteCount,
      playerParty,
      editingTurn,
      searchCooldownRemaining,
      travelUnavailableReason,
      world,
      travelReachability.destinations,
      blockedKnockTargets,
    ]
  );

  const effectiveRawInput = useMemo(
    () => formatActiveSlashCommand(activeSlash, inputText),
    [activeSlash, inputText]
  );
  const cleanEffectiveRawInput = useMemo(
    () => extractClientNarratorGuidance(effectiveRawInput).cleanText,
    [effectiveRawInput]
  );

  const slashAutocomplete = useMemo(() => {
    if (mentionPickerOpen || slashPickerDismissed) return null;
    return detectSlashAutocompleteContext(
      inputText,
      slashCursorPos,
      activeSlash,
      slashAvailabilityContext
    );
  }, [
    mentionPickerOpen,
    slashPickerDismissed,
    inputText,
    slashCursorPos,
    activeSlash,
    slashAvailabilityContext,
  ]);

  const slashPickerItems = slashAutocomplete?.items ?? EMPTY_SLASH_PICKER_ITEMS;
  const slashPickerOpen = Boolean(
    slashAutocomplete && slashPickerItems.length > 0
  );
  const slashPickerStage = slashAutocomplete?.stage ?? "command";
  const slashPickerQuery = slashAutocomplete?.query;
  const firstEnabledSlashIndex = useMemo(
    () =>
      slashAutocomplete?.items?.length
        ? findFirstEnabledIndex(slashAutocomplete.items)
        : 0,
    [slashAutocomplete]
  );

  useEffect(() => {
    if (!slashPickerOpen) {
      setSlashSelectedIndex(0);
      return;
    }
    setSlashSelectedIndex(firstEnabledSlashIndex);
  }, [
    slashPickerStage,
    slashPickerQuery,
    slashPickerOpen,
    slashAvailabilityContext,
    firstEnabledSlashIndex,
    setSlashSelectedIndex,
  ]);

  const slashHardError = useMemo(
    () =>
      submitSlashError ??
      validateSlashCommandInput(
        cleanEffectiveRawInput,
        activeSlash,
        slashAvailabilityContext
      ),
    [
      submitSlashError,
      cleanEffectiveRawInput,
      activeSlash,
      slashAvailabilityContext,
    ]
  );

  const slashSyntaxHint = useMemo(
    () => getActiveSlashHint(activeSlash),
    [activeSlash]
  );

  const locationNameById = useMemo(
    () =>
      Object.fromEntries(
        bundle.visible_locations.map((loc) => [loc.id, loc.name])
      ),
    [bundle.visible_locations]
  );

  const charLocationMap = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(bundle.character_states ?? {}).map(([cid, st]) => [
          cid,
          st.current_location_id,
        ])
      ),
    [bundle.character_states]
  );

  const partyCommandState = useMemo(() => {
    if (!isPartySlashCommand(cleanEffectiveRawInput)) {
      return { action: null, error: null };
    }
    return parsePartySlashCommand(cleanEffectiveRawInput, {
      allCharacters: allCampaignCharacters,
      presentCharacterIds,
      activeParties,
      locationNameById,
      charLocations: charLocationMap,
      povContext: bundle.campaign,
    });
  }, [
    cleanEffectiveRawInput,
    allCampaignCharacters,
    presentCharacterIds,
    activeParties,
    locationNameById,
    charLocationMap,
    bundle.campaign,
  ]);

  const choiceSlashWarning = useMemo(
    () => computeChoiceSlashWarning(cleanEffectiveRawInput),
    [cleanEffectiveRawInput]
  );

  const remoteCommsEnabled =
    bundle.campaign.world_settings?.remote_comms_enabled ?? true;
  const activeDiscovery = useMemo(() => resolveBundleDiscoveredState(bundle), [bundle]);
  const metCharacterIdSet = useMemo(() => new Set(activeDiscovery.met_character_ids), [activeDiscovery.met_character_ids]);
  const whisperEligibleCharacters = useMemo(() => {
    const presentSet = new Set(presentCharacterIds);
    return allCampaignCharacters.filter((c) =>
      isBundledCharacterEligibleForRemoteMention({
        char: c,
        isColocated: presentSet.has(c.id) || adjacentThresholdIds.has(c.id),
        unlockLore,
        metCharacterIds: metCharacterIdSet,
        activeParties,
        movementPlan: bundle.character_states?.[c.id]?.movement_plan ?? null,
        povContext: bundle.campaign,
      })
    );
  }, [
    allCampaignCharacters,
    presentCharacterIds,
    adjacentThresholdIds,
    unlockLore,
    metCharacterIdSet,
    activeParties,
    bundle.character_states,
    bundle.campaign,
  ]);
  const whisperPickerCharacters = useMemo(
    () =>
      selectWhisperPickerCharacters(
        remoteCommsEnabled,
        whisperEligibleCharacters,
        presentCharacters,
        adjacentThresholdIds
      ),
    [
      remoteCommsEnabled,
      whisperEligibleCharacters,
      presentCharacters,
      adjacentThresholdIds,
    ]
  );

  const mentionPool =
    mentionMode === "whisper" ? whisperPickerCharacters : mentionCandidates;

  const filteredMentionCharacters = useMemo(() => {
    const clean = mentionQuery.trim().toLowerCase();
    if (!clean) return mentionPool;
    return mentionPool.filter(
      (c) =>
        c.name.toLowerCase().includes(clean) ||
        (c.tagline && c.tagline.toLowerCase().includes(clean))
    );
  }, [mentionPool, mentionQuery]);

  const mentionPickerItems = useMemo(
    () => buildMentionPickerItems(mentionPool, mentionQuery, mentionMode),
    [mentionPool, mentionQuery, mentionMode]
  );

  useEffect(() => {
    setMentionSelectedIndex(0);
  }, [mentionQuery, mentionMode]);

  const decomposedInput = useMemo(() => {
    if (activeSlash) {
      const extracted = extractClientNarratorGuidance(inputText);
      return {
        raw_message: inputText,
        public_text: extracted.cleanText,
        whispers: [],
        whispers_by_character_id: {},
        remote_whispers: [],
        prose_guidance: extracted.proseGuidance,
        narrator_lines: extracted.narratorLines,
      };
    }
    return decomposeClientUserMessage(
      inputText,
      allCampaignCharacters,
      presentCharacterIds,
      {
        allowRemote: remoteCommsEnabled,
        thresholdCharacterIds: adjacentThresholdIds,
      }
    );
  }, [
    activeSlash,
    inputText,
    allCampaignCharacters,
    presentCharacterIds,
    remoteCommsEnabled,
    adjacentThresholdIds,
  ]);

  const focusTextareaAt = (pos: number) => {
    setTimeout(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(pos, pos);
      }
    }, 0);
  };

  const checkAndTriggerMention = (
    newText: string,
    cursorOffset?: number,
    slashOverride: ActiveSlashCommand | null = activeSlash
  ) => {
    const textarea = textareaRef.current;
    const cursorPos = cursorOffset ?? textarea?.selectionStart ?? newText.length;
    const textBeforeCursor = newText.slice(0, cursorPos);
    const lastNewlineIdx = textBeforeCursor.lastIndexOf("\n");
    const lineStartIdx = lastNewlineIdx === -1 ? 0 : lastNewlineIdx + 1;
    const lineBeforeCursor = textBeforeCursor.slice(lineStartIdx);

    if (
      lineStartIdx === 0 &&
      (slashOverride === null || slashOverride.command === "party")
    ) {
      const prefix = getSlashCommandPrefix(slashOverride);
      const partyCtx = detectPartyMentionContext(
        prefix + newText,
        prefix.length + cursorPos,
        {
          allCharacters: allCampaignCharacters,
          presentCharacterIds,
          activeParties,
          povContext: bundle.campaign,
        }
      );
      if (partyCtx) {
        setMentionMode(partyCtx.mode);
        setMentionTriggerStart(
          Math.max(0, partyCtx.triggerStart - prefix.length)
        );
        setMentionCandidates(partyCtx.candidates);
        setMentionQuery(partyCtx.query);
        setMentionPickerOpen(partyCtx.candidates.length > 0);
        return;
      }
    }

    if (slashOverride !== null) {
      if (
        lineStartIdx > 0 &&
        lineBeforeCursor.startsWith("@") &&
        !lineBeforeCursor.includes(":")
      ) {
        const query = lineBeforeCursor.slice(1);
        if (buildMentionPickerItems([], query, "narrator_only").length > 0) {
          setMentionMode("narrator_only");
          setMentionTriggerStart(lineStartIdx);
          setMentionCandidates([]);
          setMentionQuery(query);
          setMentionPickerOpen(true);
          return;
        }
      }
      setMentionPickerOpen(false);
      return;
    }

    if (lineBeforeCursor.startsWith("@") && !lineBeforeCursor.includes(":")) {
      const query = lineBeforeCursor.slice(1);
      const items = buildMentionPickerItems(
        whisperPickerCharacters,
        query,
        "whisper"
      );
      setMentionMode("whisper");
      setMentionTriggerStart(lineStartIdx);
      setMentionCandidates(whisperPickerCharacters);
      setMentionQuery(query);
      setMentionPickerOpen(items.length > 0);
    } else {
      setMentionPickerOpen(false);
    }
  };

  const handleComposerInputChange = (nextVal: string, cursorPos: number) => {
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);

    if (
      activeSlash?.command === "travel" &&
      activeSlash.targetLocationId &&
      nextVal !== (activeSlash.targetLocationLabel ?? "")
    ) {
      const unboundTravel: ActiveSlashCommand = {
        command: "travel",
        subcommand: null,
      };
      setActiveSlash(unboundTravel);
      setInputText(nextVal);
      setSlashCursorPos(cursorPos);
      checkAndTriggerMention(nextVal, cursorPos, unboundTravel);
      return;
    }

    const promoted = tryPromoteSlashInput(
      nextVal,
      cursorPos,
      activeSlash,
      slashAvailabilityContext
    );
    if (promoted) {
      setActiveSlash(promoted.activeSlash);
      setInputText(promoted.nextText);
      setSlashCursorPos(promoted.nextCursorPos);
      checkAndTriggerMention(
        promoted.nextText,
        promoted.nextCursorPos,
        promoted.activeSlash
      );
      focusTextareaAt(promoted.nextCursorPos);
      return;
    }

    setInputText(nextVal);
    setSlashCursorPos(cursorPos);
    checkAndTriggerMention(nextVal, cursorPos, activeSlash);
  };

  const handleComposerCursorChange = (cursorPos: number) => {
    setSlashCursorPos(cursorPos);
    checkAndTriggerMention(inputText, cursorPos, activeSlash);
  };

  const handleSelectSlashItem = (item: SlashPickerItem) => {
    if (!item.available) return;
    if (item.stage === "location" && item.locationId) {
      const boundLabel = item.label;
      if (item.commandId === "knock") {
        setActiveSlash({
          command: "knock",
          subcommand: null,
          targetLocationId: item.locationId,
          targetLocationLabel: boundLabel,
          targetLocationBreadcrumb: boundLabel,
        });
        setInputText("");
        setSlashCursorPos(0);
        setSubmitSlashError(null);
        setSlashPickerDismissed(true);
        setMentionPickerOpen(false);
        focusTextareaAt(0);
        return;
      }
      setActiveSlash({
        command: "travel",
        subcommand: null,
        targetLocationId: item.locationId,
        targetLocationLabel: boundLabel,
        targetLocationBreadcrumb: item.breadcrumb ?? null,
      });
      setInputText(boundLabel);
      setSlashCursorPos(boundLabel.length);
      setSubmitSlashError(null);
      setSlashPickerDismissed(true);
      setMentionPickerOpen(false);
      focusTextareaAt(boundLabel.length);
      return;
    }
    const start = slashAutocomplete?.tokenStart ?? 0;
    const end = slashAutocomplete?.tokenEnd ?? inputText.length;
    const before = inputText.slice(0, start);
    const after = inputText.slice(end).replace(/^[ \t]+/, "");
    const nextText = `${before}${after}`;
    const nextCursorPos = before.length;
    const nextSlash: ActiveSlashCommand =
      item.stage === "subcommand"
        ? { command: "party", subcommand: item.subcommandId }
        : { command: item.commandId, subcommand: null };

    setActiveSlash(nextSlash);
    setInputText(nextText);
    setSlashCursorPos(nextCursorPos);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    checkAndTriggerMention(nextText, nextCursorPos, nextSlash);
    focusTextareaAt(nextCursorPos);
  };

  const handleBackspaceSlashPill = () => {
    if (!activeSlash) return;
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    if (activeSlash.subcommand !== null) {
      const nextSlash: ActiveSlashCommand = {
        command: activeSlash.command,
        subcommand: null,
      };
      setActiveSlash(nextSlash);
      setSlashCursorPos(0);
      checkAndTriggerMention(inputText, 0, nextSlash);
      focusTextareaAt(0);
      return;
    }
    setActiveSlash(null);
    setSlashCursorPos(0);
    checkAndTriggerMention(inputText, 0, null);
    focusTextareaAt(0);
  };

  const handleClearActiveSlash = () => {
    setActiveSlash(null);
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    setSlashCursorPos(0);
    checkAndTriggerMention(inputText, 0, null);
    focusTextareaAt(0);
  };

  const handleInsertSlashFromHelp = (cmd: ActiveSlashCommand) => {
    setActiveTray("none");
    setActivePopover("none");
    setSubmitSlashError(null);
    setSlashPickerDismissed(false);
    setActiveSlash(cmd);
    setSlashCursorPos(0);
    checkAndTriggerMention(inputText, 0, cmd);
    focusTextareaAt(0);
  };

  const insertMentionPrefixAtCursor = (targetName: string) => {
    const textarea = textareaRef.current;
    const cursorPos = textarea?.selectionStart ?? inputText.length;
    const textBeforeCursor = inputText.slice(0, cursorPos);
    const lastNewlineIdx = textBeforeCursor.lastIndexOf("\n");
    const lineStartIdx = lastNewlineIdx === -1 ? 0 : lastNewlineIdx + 1;
    const nextNewlineIdx = inputText.indexOf("\n", cursorPos);
    const lineFull = inputText.slice(
      lineStartIdx,
      nextNewlineIdx === -1 ? inputText.length : nextNewlineIdx
    );

    const textBeforeLine = inputText.slice(0, lineStartIdx);
    const restOfLine = lineFull.includes(":")
      ? lineFull.slice(lineFull.indexOf(":") + 1)
      : "";
    const textAfterLine =
      nextNewlineIdx === -1 ? "" : inputText.slice(nextNewlineIdx);

    const newPrefix = `@${targetName}: `;
    const newText =
      textBeforeLine + newPrefix + restOfLine.trimStart() + textAfterLine;
    const newCursorPos = lineStartIdx + newPrefix.length;
    setInputText(newText);
    setSlashCursorPos(newCursorPos);
    setMentionPickerOpen(false);
    setMentionQuery("");
    setSubmitSlashError(null);

    setTimeout(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(newCursorPos, newCursorPos);
      }
    }, 10);
  };

  const handleSelectNarratorMention = () => {
    if (!onOpenProseGuidance) {
      insertMentionPrefixAtCursor("narrator");
      return;
    }
    const textarea = textareaRef.current;
    const cursorPos = textarea?.selectionStart ?? inputText.length;
    const { nextText, nextCursorPos } = stripMentionTriggerLine(
      inputText,
      cursorPos
    );
    setInputText(nextText);
    setSlashCursorPos(nextCursorPos);
    setMentionPickerOpen(false);
    setMentionQuery("");
    setSubmitSlashError(null);
    onOpenProseGuidance();
  };

  const handleSelectMention = (char: CharacterRecord) => {
    const textarea = textareaRef.current;
    const cursorPos = textarea?.selectionStart ?? inputText.length;

    if (
      mentionMode !== "whisper" &&
      mentionMode !== "narrator_only" &&
      mentionTriggerStart !== null
    ) {
      const { nextText, nextCursorPos } = applyPartyMentionSelection(
        inputText,
        cursorPos,
        mentionTriggerStart,
        char.name
      );
      setInputText(nextText);
      setSlashCursorPos(nextCursorPos);
      setMentionPickerOpen(false);
      setMentionQuery("");
      setTimeout(() => {
        if (textareaRef.current) {
          textareaRef.current.focus();
          textareaRef.current.setSelectionRange(nextCursorPos, nextCursorPos);
        }
      }, 10);
      return;
    }

    insertMentionPrefixAtCursor(char.name);
  };

  const handleRemoveMentionChip = (charName: string) => {
    const lines = inputText.split("\n");
    const filtered = lines.filter((l) => {
      const norm = normalizeQuotes(l).trim();
      return !norm.toLowerCase().startsWith(`@${charName.toLowerCase()}:`);
    });
    setInputText(filtered.join("\n"));
    setSubmitSlashError(null);
  };

  const travelContext = useMemo(
    () => ({
      world,
      reachability: travelReachability,
      unavailableReason: travelUnavailableReason,
    }),
    [world, travelReachability, travelUnavailableReason]
  );

  return {
    unlockLore,
    searchCooldownRemaining,
    blockedKnockTargets,
    travelContext,
    slashAvailabilityContext,
    effectiveRawInput,
    cleanEffectiveRawInput,
    slashPickerItems,
    slashPickerOpen,
    slashPickerStage,
    slashHardError,
    slashSyntaxHint,
    coLocatedPartyNpcs,
    partyCommandState,
    choiceSlashWarning,
    mentionPickerOpen,
    setMentionPickerOpen,
    mentionQuery,
    setMentionQuery,
    mentionSelectedIndex,
    setMentionSelectedIndex,
    mentionMode,
    mentionPool,
    filteredMentionCharacters,
    mentionPickerItems,
    decomposedInput,
    checkAndTriggerMention,
    handleComposerInputChange,
    handleComposerCursorChange,
    handleSelectSlashItem,
    handleBackspaceSlashPill,
    handleClearActiveSlash,
    handleInsertSlashFromHelp,
    handleSelectNarratorMention,
    handleSelectMention,
    handleRemoveMentionChip,
  };
}
