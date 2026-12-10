import type {
  ActiveSlashCommand,
  CampaignRoutingMode,
  DiceMode,
  GmMentionCandidate,
  GmMentionCategory,
  GmMentionRef,
  ModelRoutingConfig,
  ProseGuidanceEntry,
  TurnNodeRecord,
} from "../../../types";
import { GM_NAME, type GmMentionTrigger } from "../../../utils/gmMentions";
import type { AppendNarratorHintStatus } from "../../../utils/mentions";
import type { ActiveSlashHint } from "../../../utils/slashCommands";

export interface ChatComposerProseGuidanceProps {
  entries: ProseGuidanceEntry[];
  nonEmptyCount: number;
  autoCount?: number;
  autoModeEnabled?: boolean;
  autoModePausedForEdit?: boolean;
  firstEntryPreview: string | null;
  totalChars: number;
  isPulsing: boolean;
  notice: string | null;
  onExpand: () => void;
  onOpenForNewEntry: () => void;
  onCollapse: () => void;
  onAddEntry: () => void;
  onUpdateEntry: (id: string, text: string) => void;
  onRemoveEntry: (id: string) => void;
  onClearAll: () => void;
  onToggleAutoMode?: (enabled: boolean) => void;
  onOpenProseVariety?: () => void;
  onStageInlineLine: (lineText: string) => AppendNarratorHintStatus;
  onDismissNotice: () => void;
  registerRowInputRef?: (id: string, el: HTMLInputElement | null) => void;
}

export interface ChatComposerGmProps {
  isActive: boolean;
  isStreaming: boolean;
  isCampaignStreaming: boolean;
  draftText: string;
  pinnedMentions: GmMentionRef[];
  mentionTrigger: GmMentionTrigger | null;
  mentionPopoverOpen: boolean;
  mentionItems: GmMentionCandidate[];
  mentionLoading: boolean;
  mentionSelectedIndex: number;
  onHoverMentionIndex: (idx: number) => void;
  onDraftChange: (nextText: string, cursorPos: number) => void;
  onDraftCursorChange: (cursorPos: number) => void;
  onSelectMentionCategory: (category: GmMentionCategory) => void;
  onSelectMentionCandidate: (candidate: GmMentionCandidate) => void;
  onPopCategoryToBrowse: () => boolean;
  onDismissMentionPopover: () => void;
  onRemovePinnedMention: (ref: GmMentionRef) => void;
  onInsertAtTrigger: () => void;
  onSend: () => void;
  onStop: () => void;
  onToggleOpen: () => void;
  onMinimize: () => void;
}

export interface PassTimePreset {
  label: string;
  elapsedMinutes?: number;
  customText?: string;
}

export const PASS_TIME_DURATION_PRESETS: PassTimePreset[] = [
  { label: "5 min", elapsedMinutes: 5 },
  { label: "15 min", elapsedMinutes: 15 },
  { label: "30 min", elapsedMinutes: 30 },
  { label: "1 hour", elapsedMinutes: 60 },
  { label: "4 hours", elapsedMinutes: 240 },
];

export function isCoarsePointerDevice(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(pointer: coarse)").matches
  );
}

export function isDiceOverrideInvalid(
  diceMode: DiceMode,
  diceOverride: string
): boolean {
  if (diceMode !== "forced") return false;
  const trimmed = diceOverride.trim();
  if (trimmed === "") return false;
  const parsed = parseInt(diceOverride, 10);
  return isNaN(parsed) || parsed < 1 || parsed > 20;
}

export function cycleNextDiceMode(
  prev: DiceMode,
  hasActiveGates: boolean
): { nextMode: DiceMode; clearOverride: boolean } {
  if (prev === "auto") {
    return { nextMode: "forced", clearOverride: false };
  }
  if (prev === "forced") {
    return {
      nextMode: hasActiveGates ? "auto" : "disabled",
      clearOverride: true,
    };
  }
  return { nextMode: "auto", clearOverride: false };
}

export function isComposerSendDisabled({
  isBusy,
  slashHardError,
  partySlashWarning,
  inputText,
  activeSlash,
  totalStagedOptionsCount,
  diceMode,
  diceOverride,
}: {
  isBusy: boolean;
  slashHardError?: string | null;
  partySlashWarning?: string | null;
  inputText: string;
  activeSlash: ActiveSlashCommand | null;
  totalStagedOptionsCount: number;
  diceMode: DiceMode;
  diceOverride: string;
}): boolean {
  return (
    isBusy ||
    Boolean(slashHardError) ||
    Boolean(partySlashWarning) ||
    (!inputText.trim() && !activeSlash && totalStagedOptionsCount === 0) ||
    isDiceOverrideInvalid(diceMode, diceOverride)
  );
}

export function getComposerPlaceholder({
  hasActiveSlashSpec,
  slashSyntaxHint,
  editingTurn,
  totalStagedOptionsCount,
  presentCharactersCount,
  activeLocationName,
  characterName,
}: {
  hasActiveSlashSpec: boolean;
  slashSyntaxHint: ActiveSlashHint | null;
  editingTurn: TurnNodeRecord | null;
  totalStagedOptionsCount: number;
  presentCharactersCount: number;
  activeLocationName?: string;
  characterName: string;
}): string {
  if (hasActiveSlashSpec) {
    return slashSyntaxHint?.placeholder || "Press Enter to run...";
  }
  if (editingTurn) {
    return "Edit your action or dialogue... (Modify text, @whispers, dice, or staged choices)";
  }
  if (totalStagedOptionsCount > 0) {
    return "Optional user action / dialogue (Leave blank to let characters act on your staged choices)...";
  }
  if (presentCharactersCount === 0) {
    return `You are alone in ${activeLocationName || "this location"}. Describe your action... (Type / for commands, @ for comms)`;
  }
  return `Write your action or dialogue to ${characterName}... (Type / for commands, @ for whispers)`;
}

export function getEnabledRoutingRules(
  routingConfig?: ModelRoutingConfig | null
): ModelRoutingConfig["rules"] {
  return (routingConfig?.rules ?? []).filter((r) => r.enabled);
}

export function formatRouteButtonLabel({
  nextTurnRouteOverride,
  campaignRoutingMode,
  pinnedRoutingRuleId,
  enabledRoutingRules,
}: {
  nextTurnRouteOverride?: string | null;
  campaignRoutingMode: CampaignRoutingMode;
  pinnedRoutingRuleId?: string | null;
  enabledRoutingRules: ModelRoutingConfig["rules"];
}): string {
  if (nextTurnRouteOverride) {
    if (nextTurnRouteOverride === "primary") {
      return "Next: Primary";
    }
    const found = enabledRoutingRules.find((r) => r.id === nextTurnRouteOverride);
    return `Next: ${found?.name ?? "Rule"}`;
  }
  if (campaignRoutingMode === "off") {
    return "Route: Off";
  }
  if (campaignRoutingMode === "pinned") {
    const found = enabledRoutingRules.find((r) => r.id === pinnedRoutingRuleId);
    return `Pin: ${found?.name ?? "Rule"}`;
  }
  return "Route: Auto";
}

export function formatGmComposerPlaceholder(): string {
  return `Ask ${GM_NAME} (OOC) — type @ to browse Characters, Lore, Locations, Containers, or Turns...`;
}

export function parseCssPixelValue(
  raw: string | null | undefined,
  fallbackPx: number
): number {
  if (!raw) return fallbackPx;
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return fallbackPx;
  }
  return parsed;
}

export function computeComposerTextareaHeight(
  scrollHeight: number,
  minHeightPx: number,
  maxHeightPx: number
): { heightPx: number; isOverflowing: boolean } {
  const safeMin = Math.max(0, minHeightPx);
  const safeMax = Math.max(safeMin, maxHeightPx);
  const safeScroll = Number.isFinite(scrollHeight) ? scrollHeight : safeMin;
  const clamped = Math.min(safeMax, Math.max(safeMin, safeScroll));
  return {
    heightPx: Math.ceil(clamped),
    isOverflowing: safeScroll > safeMax + 1,
  };
}
