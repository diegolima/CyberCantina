import type { TurnTreeNodeLike } from "../../../utils/turnTree";
import {
  type ActiveSlashCommand,
  type CampaignStreamError,
  type CharacterChoiceSet,
  type CharacterRecord,
  type DiceMode,
  MAX_CHOICE_LABEL_LENGTH,
  MAX_CHOICE_OPTIONS,
  type NarrativeMode,
  type ProseGuidanceEntry,
  type TurnNodeRecord,
} from "../../../types";
import { isChoiceSlashCommand } from "../../../utils/choiceCommand";
import { isControlledActorId, type PovActorContext } from "../../../utils/actorIdentity";

export interface StashedComposerDraft {
  inputText: string;
  activeSlash: ActiveSlashCommand | null;
  diceMode: DiceMode;
  diceOverride: string;
  stagedChoices: Record<string, CharacterChoiceSet>;
  stagedProseGuidance: ProseGuidanceEntry[];
}

export function buildPresentCharacters(
  presentCharacterIds: string[] | undefined,
  characterRecords: Record<string, CharacterRecord> | undefined,
  fallbackCharacter: CharacterRecord | null
): CharacterRecord[] {
  const rawIds =
    presentCharacterIds !== undefined
      ? presentCharacterIds
      : fallbackCharacter
        ? [fallbackCharacter.id]
        : [];
  const uniqueIds = Array.from(new Set(rawIds));
  return uniqueIds.map((id) => {
    const rec = characterRecords?.[id];
    if (rec) return rec;
    if (fallbackCharacter && id === fallbackCharacter.id) return fallbackCharacter;
    return { id, name: "Character" } as CharacterRecord;
  });
}

export function buildAllCampaignCharacters(
  characterRecords: Record<string, CharacterRecord> | undefined,
  fallbackCharacter: CharacterRecord | null,
  povContext?: PovActorContext
): CharacterRecord[] {
  const map = new Map<string, CharacterRecord>();
  const shouldInclude = (c: CharacterRecord | null | undefined): c is CharacterRecord =>
    Boolean(
      c &&
        c.id &&
        c.character_scope !== "campaign_persona" &&
        !isControlledActorId(c.id, povContext)
    );
  if (characterRecords) {
    Object.values(characterRecords).forEach((c) => {
      if (shouldInclude(c)) map.set(c.id, c);
    });
  }
  if (shouldInclude(fallbackCharacter)) {
    map.set(fallbackCharacter.id, fallbackCharacter);
  }
  return Array.from(map.values());
}

export function computeChoiceSlashWarning(
  cleanEffectiveRawInput: string
): string | null {
  if (!isChoiceSlashCommand(cleanEffectiveRawInput)) return null;
  const body = cleanEffectiveRawInput
    .trim()
    .replace(/^\/choices?\s*/i, "")
    .trim();
  const colonIdx = body.indexOf(":");
  const optionsPart =
    colonIdx !== -1
      ? body.slice(colonIdx + 1).trim()
      : body.includes("|")
      ? body
      : "";
  if (!optionsPart) return null;
  const segments = optionsPart.split("|");
  const overLimit = segments
    .map((s) =>
      s
        .replace(
          /@(critfail|botch|crit(?:ical)?|success|pass|fail(?:ure)?|any)\b/i,
          ""
        )
        .trim()
    )
    .filter((lbl) => lbl.length > MAX_CHOICE_LABEL_LENGTH);
  if (overLimit.length > 0) {
    return `Choice label exceeds ${MAX_CHOICE_LABEL_LENGTH} character limit (will be trimmed)`;
  }
  return null;
}

export function cleanStagedChoicesForSend(
  stagedChoices: Record<string, CharacterChoiceSet>
): Record<string, CharacterChoiceSet> | undefined {
  const cleaned: Record<string, CharacterChoiceSet> = {};
  for (const [cid, cs] of Object.entries(stagedChoices)) {
    const validOpts = cs.options
      .filter((o) => o.label.trim().length > 0)
      .slice(0, MAX_CHOICE_OPTIONS)
      .map((o) => ({
        ...o,
        label: o.label.trim().slice(0, MAX_CHOICE_LABEL_LENGTH),
      }));
    if (validOpts.length > 0) {
      cleaned[cid] = {
        ...cs,
        options: validOpts,
      };
    }
  }
  return Object.keys(cleaned).length > 0 ? cleaned : undefined;
}

export function inferNarratorTurnOptions(
  turn: TurnNodeRecord,
  customMessage?: string
): {
  isNarrator: boolean;
  narrativeMode?: NarrativeMode;
  narratorDirective?: string;
  durationMinutes?: number;
} {
  if (turn.actor_id !== "__narrator__") {
    return { isNarrator: false };
  }

  const msg = (customMessage ?? turn.user_message).trim();
  const lower = msg.toLowerCase();

  if (lower.includes("describe the current scene")) {
    return { isNarrator: true, narrativeMode: "describe" };
  }

  if (
    lower.includes("advance the story") ||
    lower.includes("wait for") ||
    lower.includes("minutes elapse")
  ) {
    const durationMinutes = parseReadableWaitMinutes(msg);
    const directiveMatch = msg.match(/^\[Advance the story:\s*(.*?)\]$/i);
    const directive = directiveMatch ? directiveMatch[1].trim() : undefined;
    return {
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes,
      narratorDirective: directive,
    };
  }

  if (lower.includes("complication")) {
    const dirMatch = msg.match(/^\[Introduce a complication:\s*(.*?)\]$/i);
    const directive = dirMatch ? dirMatch[1].trim() : undefined;
    return {
      isNarrator: true,
      narrativeMode: "complication",
      narratorDirective: directive,
    };
  }

  if (lower.includes("perception") || lower.includes("examine the scene")) {
    const dirMatch = msg.match(/^\[Perception check:\s*(.*?)\]$/i);
    const directive = dirMatch
      ? dirMatch[1].trim()
      : msg.replace(/^\[|\]$/g, "").trim();
    return {
      isNarrator: true,
      narrativeMode: "custom",
      narratorDirective: directive,
    };
  }

  return {
    isNarrator: true,
    narrativeMode: "custom",
    narratorDirective: msg.replace(/^\[|\]$/g, ""),
  };
}

function parseReadableWaitMinutes(msg: string): number | undefined {
  const legacyMatch = /^\[Advance the story:\s*wait\s+for\s+(\d+)\s*minutes?\]$/i.exec(
    msg.trim()
  );
  if (legacyMatch) {
    const parsed = parseInt(legacyMatch[1], 10);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
  }
  const compactMatch = /(?:wait\s+for\s+|\()((?:\d+[dhm]\s*)+)(?:\)|\]|$)/i.exec(
    msg
  );
  if (!compactMatch) return undefined;
  let total = 0;
  let matchedAny = false;
  const tokRe = /(\d+)([dhm])/gi;
  let tok: RegExpExecArray | null;
  while ((tok = tokRe.exec(compactMatch[1])) !== null) {
    matchedAny = true;
    const val = parseInt(tok[1], 10);
    const unit = tok[2].toLowerCase();
    total += val * (unit === "d" ? 1440 : unit === "h" ? 60 : 1);
  }
  return matchedAny && total > 0 ? total : undefined;
}

export function resolveReplayWaitDurationMinutes(
  turn: TurnNodeRecord,
  inferredDuration?: number
): number | undefined {
  return turn.pre_turn?.locked_elapsed_minutes ?? inferredDuration;
}

export function computeTurnTreeMeta(
  allTurnNodes: readonly TurnTreeNodeLike[],
  lastBranchTurnId?: string | null
): {
  siblingsByParent: Record<string, TurnTreeNodeLike[]>;
  childCountByParent: Record<string, number>;
  activeLeafContinuationCount: number;
} {
  const siblingsByParent: Record<string, TurnTreeNodeLike[]> = {};
  const childCountByParent: Record<string, number> = {};
  for (const node of allTurnNodes) {
    const key = node.parent_turn_id ?? "ROOT";
    if (!siblingsByParent[key]) siblingsByParent[key] = [];
    siblingsByParent[key].push(node);
    if (node.parent_turn_id) {
      childCountByParent[node.parent_turn_id] =
        (childCountByParent[node.parent_turn_id] ?? 0) + 1;
    }
  }
  const activeLeafContinuationCount = lastBranchTurnId
    ? childCountByParent[lastBranchTurnId] ?? 0
    : 0;
  return {
    siblingsByParent,
    childCountByParent,
    activeLeafContinuationCount,
  };
}

export function formatCollapsedPresenceLabel(presentCount: number): string {
  return presentCount === 0 ? "Alone" : `${presentCount} here`;
}

export function getTurnErrorHeading(kind: CampaignStreamError["kind"]): string {
  if (kind === "action") return "Action Error:";
  if (kind === "turn_post_save") return "Turn Finalization Error:";
  return "Turn Error:";
}

/**
 * Decide whether a TurnCard can safely use `content-visibility: auto`.
 * Always returns false for active/editing/highlighted/popover-open turns,
 * the top 3 turns of an expanded chapter, and the latest 3 unchaptered turns.
 */
export function shouldDeferTurnCardRendering(params: {
  isInsideChapter: boolean;
  turnIndex: number;
  segmentLength: number;
  isEditing: boolean;
  isHighlighted: boolean;
  hasOpenPopover: boolean;
}): boolean {
  if (params.isEditing || params.isHighlighted || params.hasOpenPopover) {
    return false;
  }
  if (params.isInsideChapter) {
    return params.turnIndex >= 3;
  }
  return params.segmentLength - params.turnIndex > 3;
}
