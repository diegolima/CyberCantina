import type {
  ActiveSlashCommand,
  SlashCommandId,
} from "../types";
import {
  buildTravelDestinationChoices,
  validateTravelDestinationSelection,
} from "./fastTravelRouting";
import {
  buildKnockDestinationChoices,
  validateKnockDestinationSelection,
} from "./knockSlashHelpers";
import {
  COMMAND_BY_ID,
  PARTY_SUBCOMMANDS,
  PARTY_SUB_BY_ID,
  SLASH_COMMANDS,
  getCommandAvailability,
  getLocationSearchCooldownRemaining,
  getPartySubcommandAvailability,
  getPartySubcommandSpec,
  getSlashCommandSpec,
  resolvePartySubcommandToken,
  resolveSlashCommandToken,
  SEARCH_COOLDOWN_TURNS,
  type ActiveSlashHint,
  type SlashAutocompleteContext,
  type SlashCommandAvailability,
  type SlashCommandAvailabilityContext,
  type SlashCommandSpec,
  type SlashPickerItem,
  type SlashSubcommandSpec,
} from "./slashCommandRegistry";

export {
  SLASH_COMMANDS,
  SEARCH_COOLDOWN_TURNS,
  getLocationSearchCooldownRemaining,
  getSlashCommandSpec,
  getPartySubcommandSpec,
  resolveSlashCommandToken,
  resolvePartySubcommandToken,
  getCommandAvailability,
  getPartySubcommandAvailability,
  type ActiveSlashHint,
  type SlashAutocompleteContext,
  type SlashCommandAvailability,
  type SlashCommandAvailabilityContext,
  type SlashCommandSpec,
  type SlashPickerItem,
  type SlashSubcommandSpec,
};

export function getSlashCommandPrefix(active: ActiveSlashCommand | null): string {
  if (!active) return "";
  if (active.command === "party" && active.subcommand) {
    return `/party ${active.subcommand} `;
  }
  return `/${active.command} `;
}

export function formatActiveSlashCommand(
  active: ActiveSlashCommand | null,
  argText: string
): string {
  if (!active) return argText;
  const prefix = getSlashCommandPrefix(active);
  const trimmedArgs = argText.replace(/^\s+/, "");
  if (!trimmedArgs) {
    return prefix.trimEnd();
  }
  return `${prefix}${trimmedArgs}`;
}

export function getActiveSlashHint(
  active: ActiveSlashCommand | null
): ActiveSlashHint | null {
  if (!active) return null;
  if (active.command === "party" && active.subcommand) {
    const subSpec = PARTY_SUB_BY_ID[active.subcommand];
    return {
      syntax: subSpec.syntax,
      example: subSpec.example,
      placeholder: subSpec.placeholder,
      showStrip: true,
    };
  }
  const spec = COMMAND_BY_ID[active.command];
  return {
    syntax: spec.syntax,
    example: spec.example,
    placeholder: spec.placeholder,
    showStrip: spec.acceptsArgs,
  };
}

function buildCommandPickerItem(
  spec: SlashCommandSpec,
  matchedAlias: string | null,
  ctx: SlashCommandAvailabilityContext
): SlashPickerItem {
  const avail = getCommandAvailability(spec.id, ctx);
  return {
    key: `cmd:${spec.id}`,
    stage: "command",
    commandId: spec.id,
    subcommandId: null,
    label: spec.name,
    syntax: spec.shortSyntax,
    description: spec.description,
    iconKey: spec.iconKey,
    accent: spec.accent,
    matchedAlias,
    available: avail.available,
    unavailableReason: avail.reason,
  };
}

function buildSubcommandPickerItem(
  sub: SlashSubcommandSpec,
  ctx: SlashCommandAvailabilityContext
): SlashPickerItem {
  const avail = getPartySubcommandAvailability(sub.id, ctx);
  return {
    key: `sub:party:${sub.id}`,
    stage: "subcommand",
    commandId: "party",
    subcommandId: sub.id,
    label: sub.label,
    syntax: sub.shortSyntax,
    description: sub.description,
    iconKey: "users",
    accent: "violet",
    matchedAlias: null,
    available: avail.available,
    unavailableReason: avail.reason,
  };
}

function findStage1Items(
  query: string,
  ctx: SlashCommandAvailabilityContext
): SlashPickerItem[] {
  const q = query.trim().toLowerCase();
  if (!q) {
    return SLASH_COMMANDS.map((spec) => buildCommandPickerItem(spec, null, ctx));
  }

  const tier1: SlashPickerItem[] = [];
  const tier2: SlashPickerItem[] = [];
  const tier3: SlashPickerItem[] = [];
  const tier4: SlashPickerItem[] = [];

  for (const spec of SLASH_COMMANDS) {
    const nameLow = spec.name.toLowerCase();
    if (nameLow.startsWith(q)) {
      tier1.push(buildCommandPickerItem(spec, null, ctx));
      continue;
    }
    if (nameLow.includes(q)) {
      tier2.push(buildCommandPickerItem(spec, null, ctx));
      continue;
    }
    const aliasPrefix = spec.aliases.find((a) => a.toLowerCase().startsWith(q));
    if (aliasPrefix) {
      tier3.push(buildCommandPickerItem(spec, aliasPrefix, ctx));
      continue;
    }
    const aliasSub = spec.aliases.find((a) => a.toLowerCase().includes(q));
    if (aliasSub) {
      tier4.push(buildCommandPickerItem(spec, aliasSub, ctx));
    }
  }

  return [...tier1, ...tier2, ...tier3, ...tier4];
}

function findStage2Items(
  query: string,
  ctx: SlashCommandAvailabilityContext
): SlashPickerItem[] {
  const q = query.trim().toLowerCase();
  if (!q) {
    return PARTY_SUBCOMMANDS.map((sub) => buildSubcommandPickerItem(sub, ctx));
  }
  const tier1: SlashPickerItem[] = [];
  const tier2: SlashPickerItem[] = [];
  for (const sub of PARTY_SUBCOMMANDS) {
    const lbl = sub.label.toLowerCase();
    if (lbl.startsWith(q)) {
      tier1.push(buildSubcommandPickerItem(sub, ctx));
    } else if (lbl.includes(q)) {
      tier2.push(buildSubcommandPickerItem(sub, ctx));
    }
  }
  return [...tier1, ...tier2];
}

function computeTokenEnd(text: string, fromIdx: number): number {
  let idx = fromIdx;
  while (idx < text.length && !/\s/.test(text[idx])) {
    idx++;
  }
  return idx;
}

export function detectSlashAutocompleteContext(
  inputText: string,
  cursorPos: number,
  activeSlash: ActiveSlashCommand | null,
  ctx: SlashCommandAvailabilityContext
): SlashAutocompleteContext | null {
  const clampedCursor = Math.max(0, Math.min(cursorPos, inputText.length));
  const beforeCursor = inputText.slice(0, clampedCursor);

  if (activeSlash === null) {
    if (beforeCursor.includes("\n")) return null;
    const match = /^(\s*)\/([^\s]*)$/.exec(beforeCursor);
    if (!match) return null;
    const query = match[2];
    const tokenStart = match[1].length;
    const tokenEnd = computeTokenEnd(inputText, tokenStart);
    const items = findStage1Items(query, ctx);
    if (items.length === 0) return null;
    return {
      stage: "command",
      query,
      tokenStart,
      tokenEnd,
      items,
    };
  }

  if (activeSlash.command === "party" && activeSlash.subcommand === null) {
    if (beforeCursor.includes("\n") || inputText.includes("@")) return null;
    const match = /^(\s*)([^\s]*)$/.exec(beforeCursor);
    if (!match) return null;
    const query = match[2];
    if (query.startsWith("@")) return null;
    const items = findStage2Items(query, ctx);
    if (items.length === 0) return null;
    return {
      stage: "subcommand",
      query,
      tokenStart: match[1].length,
      tokenEnd: computeTokenEnd(inputText, match[1].length),
      items,
    };
  }

  if (activeSlash.command === "travel" && !activeSlash.targetLocationId) {
    if (!getCommandAvailability("travel", ctx).available) return null;
    const items = buildTravelDestinationChoices(
      ctx.travelDestinations ?? [],
      beforeCursor
    );
    if (items.length === 0) return null;
    return {
      stage: "location",
      query: beforeCursor,
      tokenStart: 0,
      tokenEnd: inputText.length,
      items,
    };
  }

  if (activeSlash.command === "knock" && !activeSlash.targetLocationId) {
    if (!getCommandAvailability("knock", ctx).available) return null;
    const items = buildKnockDestinationChoices(
      ctx.knockTargets ?? [],
      beforeCursor
    );
    if (items.length === 0) return null;
    return {
      stage: "location",
      query: beforeCursor,
      tokenStart: 0,
      tokenEnd: inputText.length,
      items,
    };
  }

  return null;
}

export function findFirstEnabledIndex(items: readonly SlashPickerItem[]): number {
  return items.findIndex((i) => i.available);
}

export function findNextEnabledIndex(
  items: readonly SlashPickerItem[],
  currentIdx: number,
  delta: 1 | -1
): number {
  if (items.length === 0) return -1;
  const anyEnabled = items.some((i) => i.available);
  if (!anyEnabled) return -1;
  let idx = currentIdx;
  if (idx < 0 || idx >= items.length) {
    idx = delta === 1 ? -1 : 0;
  }
  for (let step = 0; step < items.length; step++) {
    idx = (idx + delta + items.length) % items.length;
    if (items[idx].available) return idx;
  }
  return -1;
}

export function tryPromoteSlashInput(
  inputText: string,
  cursorPos: number,
  activeSlash: ActiveSlashCommand | null,
  ctx: SlashCommandAvailabilityContext
): { activeSlash: ActiveSlashCommand; nextText: string; nextCursorPos: number } | null {
  const clampedCursor = Math.max(0, Math.min(cursorPos, inputText.length));

  if (activeSlash === null) {
    const match = /^(\s*)\/([a-zA-Z]+)[ \t]+([\s\S]*)$/.exec(inputText);
    if (!match) return null;
    const consumedLen = match[0].length - match[3].length;
    if (clampedCursor < consumedLen) return null;

    const spec = resolveSlashCommandToken(match[2]);
    if (!spec || !getCommandAvailability(spec.id, ctx).available) {
      return null;
    }

    let promoted: ActiveSlashCommand = { command: spec.id, subcommand: null };
    let nextText = match[3];
    let nextCursorPos = Math.max(0, clampedCursor - consumedLen);

    if (spec.id === "party") {
      const subPromotion = tryPromoteSlashInput(
        nextText,
        nextCursorPos,
        promoted,
        ctx
      );
      if (subPromotion) {
        promoted = subPromotion.activeSlash;
        nextText = subPromotion.nextText;
        nextCursorPos = subPromotion.nextCursorPos;
      }
    }

    return { activeSlash: promoted, nextText, nextCursorPos };
  }

  if (activeSlash.command === "party" && activeSlash.subcommand === null) {
    const match = /^(\s*)(disband|invite|kick|leave)[ \t]+([\s\S]*)$/i.exec(
      inputText
    );
    if (!match) return null;
    const consumedLen = match[0].length - match[3].length;
    if (clampedCursor < consumedLen) return null;

    const subSpec = resolvePartySubcommandToken(match[2]);
    if (!subSpec || !getPartySubcommandAvailability(subSpec.id, ctx).available) {
      return null;
    }

    return {
      activeSlash: { command: "party", subcommand: subSpec.id },
      nextText: match[3],
      nextCursorPos: Math.max(0, clampedCursor - consumedLen),
    };
  }

  return null;
}

export function isExactZeroArgCommandText(
  inputText: string,
  ctx: SlashCommandAvailabilityContext
): SlashCommandId | null {
  const trimmed = inputText.trim();
  const match = /^\/([a-zA-Z]+)$/.exec(trimmed);
  if (!match) return null;
  const spec = resolveSlashCommandToken(match[1]);
  if (!spec || spec.acceptsArgs) return null;
  if (!getCommandAvailability(spec.id, ctx).available) return null;
  return spec.id;
}

export function validateSlashCommandInput(
  effectiveRawInput: string,
  activeSlash: ActiveSlashCommand | null,
  ctx: SlashCommandAvailabilityContext,
  opts?: { isSubmitting?: boolean }
): string | null {
  if (activeSlash !== null) {
    const cmdAvail = getCommandAvailability(activeSlash.command, ctx);
    if (!cmdAvail.available && cmdAvail.reason) {
      return `/${activeSlash.command}: ${cmdAvail.reason}`;
    }
    if (activeSlash.command === "party" && activeSlash.subcommand) {
      const subAvail = getPartySubcommandAvailability(activeSlash.subcommand, ctx);
      if (!subAvail.available && subAvail.reason) {
        return `/party ${activeSlash.subcommand}: ${subAvail.reason}`;
      }
    }
    if (activeSlash.command === "travel" && opts?.isSubmitting) {
      const query = effectiveRawInput.replace(/^\/(?:travel|goto)(?:\s+|$)/i, "");
      return validateTravelDestinationSelection(
        query,
        activeSlash.targetLocationId,
        ctx.travelDestinations
      );
    }
    if (activeSlash.command === "knock" && opts?.isSubmitting) {
      const query = effectiveRawInput.replace(/^\/(?:knock|door|tap)(?:\s+|$)/i, "");
      return validateKnockDestinationSelection(
        query,
        activeSlash.targetLocationId,
        ctx.knockTargets
      );
    }
    return null;
  }

  const trimmed = effectiveRawInput.trimStart();
  if (!trimmed.startsWith("/")) {
    return null;
  }

  const match = /^\/([^\s]*)(\s[\s\S]*)?$/.exec(trimmed);
  const rawToken = match ? match[1] : "";
  const hasTrailingSpace = Boolean(match && match[2]);

  if (!rawToken) {
    return opts?.isSubmitting
      ? 'Unknown command "/". Type /help to see available commands.'
      : null;
  }

  const exact = resolveSlashCommandToken(rawToken);
  if (exact) {
    const cmdAvail = getCommandAvailability(exact.id, ctx);
    if (!cmdAvail.available && cmdAvail.reason) {
      return `/${exact.name}: ${cmdAvail.reason}`;
    }
    if (exact.id === "travel" && opts?.isSubmitting) {
      const arg = trimmed.slice(rawToken.length + 1).trim();
      return validateTravelDestinationSelection(arg, null, ctx.travelDestinations);
    }
    if (exact.id === "knock" && opts?.isSubmitting) {
      const arg = trimmed.slice(rawToken.length + 1).trim();
      return validateKnockDestinationSelection(arg, null, ctx.knockTargets);
    }
    return null;
  }

  const hasStage1Candidate = findStage1Items(rawToken, ctx).length > 0;
  if (!hasTrailingSpace && !opts?.isSubmitting && hasStage1Candidate) {
    return null;
  }

  return `Unknown command "/${rawToken}". Type /help to see available commands.`;
}
