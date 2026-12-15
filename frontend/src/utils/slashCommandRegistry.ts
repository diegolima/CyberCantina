import type {
  FastTravelRouteSummary,
  PartySubcommandId,
  SlashCommandAccent,
  SlashCommandIconKey,
  SlashCommandId,
  WorldStateSnapshot,
} from "../types";
import type { BlockedKnockTarget } from "./knockSlashHelpers";

export const SEARCH_COOLDOWN_TURNS = 5;

export function getLocationSearchCooldownRemaining(
  snapshot:
    | Pick<WorldStateSnapshot, "location_search_last_turn_depth">
    | null
    | undefined,
  locationId: string | null | undefined,
  nextTurnDepth: number,
  unlockLore: boolean = false
): number {
  if (unlockLore || !locationId || !snapshot?.location_search_last_turn_depth) {
    return 0;
  }
  const lastDepth = snapshot.location_search_last_turn_depth[locationId];
  if (typeof lastDepth !== "number" || !Number.isFinite(lastDepth)) {
    return 0;
  }
  const elapsed = nextTurnDepth - lastDepth;
  if (elapsed < SEARCH_COOLDOWN_TURNS) {
    return Math.max(1, SEARCH_COOLDOWN_TURNS - elapsed);
  }
  return 0;
}

export interface SlashSubcommandSpec {
  id: PartySubcommandId;
  label: string;
  syntax: string;
  shortSyntax: string;
  description: string;
  placeholder: string;
  example: string;
}

export interface SlashCommandSpec {
  id: SlashCommandId;
  name: string;
  aliases: readonly string[];
  iconKey: SlashCommandIconKey;
  accent: SlashCommandAccent;
  syntax: string;
  shortSyntax: string;
  description: string;
  placeholder: string;
  example: string;
  acceptsArgs: boolean;
  subcommands?: readonly SlashSubcommandSpec[];
}

export interface SlashCommandAvailabilityContext {
  presentCharacterCount: number;
  eligiblePartyInviteCount: number;
  inPlayerParty: boolean;
  isEditingTurn: boolean;
  searchCooldownRemaining?: number;
  travelUnavailableReason?: string | null;
  travelDestinations?: readonly FastTravelRouteSummary[];
  hasBlockedAdjacentExit?: boolean;
  knockTargets?: readonly BlockedKnockTarget[];
}

export interface SlashCommandAvailability {
  available: boolean;
  reason: string | null;
}

export interface SlashPickerItem {
  key: string;
  stage: "command" | "subcommand" | "location";
  commandId: SlashCommandId;
  subcommandId: PartySubcommandId | null;
  locationId?: string | null;
  breadcrumb?: string | null;
  etaLabel?: string | null;
  label: string;
  syntax: string;
  description: string;
  iconKey: SlashCommandIconKey;
  accent: SlashCommandAccent;
  matchedAlias: string | null;
  available: boolean;
  unavailableReason: string | null;
}

export interface SlashAutocompleteContext {
  stage: "command" | "subcommand" | "location";
  query: string;
  tokenStart: number;
  tokenEnd: number;
  items: SlashPickerItem[];
}

export interface ActiveSlashHint {
  syntax: string;
  example: string;
  placeholder: string;
  showStrip: boolean;
}

export const PARTY_SUBCOMMANDS: readonly SlashSubcommandSpec[] = Object.freeze([
  {
    id: "disband",
    label: "disband",
    syntax: "/party disband [message]",
    shortSyntax: "[message]",
    description: "Dissolve your current party via an in-character turn",
    placeholder: "Optional parting words...",
    example: "/party disband We split up here",
  },
  {
    id: "invite",
    label: "invite",
    syntax: "/party invite [@Name ...] [message]",
    shortSyntax: "[@Name ...] [message]",
    description: "Invite specific co-located NPC(s), or everyone here if omitted",
    placeholder: "@Name ... or leave blank to invite everyone here...",
    example: "/party invite @Yulia Stick close",
  },
  {
    id: "kick",
    label: "kick",
    syntax: "/party kick @Name ... [message]",
    shortSyntax: "@Name ... [message]",
    description: "Remove one or more companions from your party",
    placeholder: "@Companion ... [optional parting words]",
    example: "/party kick @Yulia Wait back at the bar",
  },
  {
    id: "leave",
    label: "leave",
    syntax: "/party leave [message]",
    shortSyntax: "[message]",
    description: "Leave your current party via an in-character farewell turn",
    placeholder: "Optional parting words...",
    example: "/party leave I need to scout ahead alone",
  },
]);

/** Canonical slash commands ordered strictly alphabetically by name. */
export const SLASH_COMMANDS: readonly SlashCommandSpec[] = Object.freeze([
  {
    id: "choice",
    name: "choice",
    aliases: Object.freeze(["choices"]),
    iconKey: "list_checks",
    accent: "emerald",
    syntax: "/choice [Name] [(DC N)]: Opt 1 [@gate] | Opt 2",
    shortSyntax: "[Name] [(DC N)]: Opt 1 [@gate] | Opt 2",
    description: "Stage Director Choices to guide an active character's cognition",
    placeholder: "Yulia (DC 14): Option 1 @success | Option 2 @fail",
    example: "/choice Yulia (DC 14): Bluff @success | Bolt @fail",
    acceptsArgs: true,
  },
  {
    id: "event",
    name: "event",
    aliases: Object.freeze(["complication"]),
    iconKey: "zap",
    accent: "amber",
    syntax: "/event [description]",
    shortSyntax: "[description]",
    description: "Introduce an unexpected external complication via the Narrator",
    placeholder: "Describe the unexpected complication (optional)...",
    example: "/event The catwalk power flickers out",
    acceptsArgs: true,
  },
  {
    id: "gm",
    name: "gm",
    aliases: Object.freeze(["neuromancer"]),
    iconKey: "compass",
    accent: "violet",
    syntax: "/gm [question]",
    shortSyntax: "[question]",
    description: "Open GM Talk with Neuromancer (or send a question immediately)",
    placeholder: "Ask Neuromancer about lore, state, or past turns (optional)...",
    example: "/gm What happened in Turn 2?",
    acceptsArgs: true,
  },
  {
    id: "help",
    name: "help",
    aliases: Object.freeze([]),
    iconKey: "help_circle",
    accent: "cyan",
    syntax: "/help",
    shortSyntax: "",
    description: "Open the slash command and composer shortcut reference tray",
    placeholder: "Press Enter to open command reference...",
    example: "/help",
    acceptsArgs: false,
  },
  {
    id: "knock",
    name: "knock",
    aliases: Object.freeze(["door", "tap"]),
    iconKey: "door_closed",
    accent: "amber",
    syntax: "/knock [door] [message]",
    shortSyntax: "[door] [message]",
    description: "Knock on an adjacent locked door or speak through its threshold",
    placeholder: "Optional message through the locked door...",
    example: '/knock Vault 2 "Are you in there?"',
    acceptsArgs: true,
  },
  {
    id: "look",
    name: "look",
    aliases: Object.freeze(["scene", "describe"]),
    iconKey: "eye",
    accent: "cyan",
    syntax: "/look",
    shortSyntax: "",
    description: "Have the Narrator describe the current room and sensory markers",
    placeholder: "Press Enter to describe current scene...",
    example: "/look",
    acceptsArgs: false,
  },
  {
    id: "narrate",
    name: "narrate",
    aliases: Object.freeze(["direct", "custom"]),
    iconKey: "sparkles",
    accent: "amber",
    syntax: "/narrate [directive]",
    shortSyntax: "[directive]",
    description: "Direct the Narrator with custom guidance (blank opens directive tray)",
    placeholder: "Custom directive for the narrator (blank opens tray)...",
    example: "/narrate Focus on the rain drumming on the skylight",
    acceptsArgs: true,
  },
  {
    id: "party",
    name: "party",
    aliases: Object.freeze([]),
    iconKey: "users",
    accent: "violet",
    syntax: "/party [invite|kick|leave|disband] [@Name ...] [message]",
    shortSyntax: "[invite|kick|leave|disband] [@Name ...] [message]",
    description: "Invite co-located NPCs or manage your active party in-character",
    placeholder: "Subcommand (invite, kick, leave, disband), @Name, or invitation...",
    example: "/party invite @Yulia Watch my six",
    acceptsArgs: true,
    subcommands: PARTY_SUBCOMMANDS,
  },
  {
    id: "search",
    name: "search",
    aliases: Object.freeze(["inspect", "investigate"]),
    iconKey: "search",
    accent: "amber",
    syntax: "/search [focus]",
    shortSyntax: "[focus]",
    description:
      "Roll DC 12 to search the current location for hidden props and secrets",
    placeholder: "Optional search focus (e.g., behind the counter, under the desk)...",
    example: "/search Behind the dusty counter",
    acceptsArgs: true,
  },
  {
    id: "travel",
    name: "travel",
    aliases: Object.freeze(["goto"]),
    iconKey: "signpost",
    accent: "cyan",
    syntax: "/travel <visited destination>",
    shortSyntax: "<destination>",
    description:
      "Fast-travel across visited, clear corridors to a known location",
    placeholder: "Filter or type a visited destination...",
    example: "/travel Secret Vault",
    acceptsArgs: true,
  },
  {
    id: "wait",
    name: "wait",
    aliases: Object.freeze(["pass"]),
    iconKey: "clock",
    accent: "amber",
    syntax: "/wait [duration or cue]",
    shortSyntax: "[duration or cue]",
    description: "Advance the World Clock without taking a character action",
    placeholder: "Duration or cue (e.g., 30m, 2h, until dawn)...",
    example: "/wait 30m",
    acceptsArgs: true,
  },
]);

export const COMMAND_BY_ID: Record<SlashCommandId, SlashCommandSpec> =
  SLASH_COMMANDS.reduce((acc, spec) => {
    acc[spec.id] = spec;
    return acc;
  }, {} as Record<SlashCommandId, SlashCommandSpec>);

export const PARTY_SUB_BY_ID: Record<PartySubcommandId, SlashSubcommandSpec> =
  PARTY_SUBCOMMANDS.reduce((acc, sub) => {
    acc[sub.id] = sub;
    return acc;
  }, {} as Record<PartySubcommandId, SlashSubcommandSpec>);

const TOKEN_LOOKUP: Map<string, SlashCommandSpec> = (() => {
  const map = new Map<string, SlashCommandSpec>();
  for (const spec of SLASH_COMMANDS) {
    map.set(spec.name.toLowerCase(), spec);
    for (const alias of spec.aliases) {
      map.set(alias.toLowerCase(), spec);
    }
  }
  return map;
})();

export function getSlashCommandSpec(id: SlashCommandId): SlashCommandSpec {
  return COMMAND_BY_ID[id];
}

export function getPartySubcommandSpec(id: PartySubcommandId): SlashSubcommandSpec {
  return PARTY_SUB_BY_ID[id];
}

export function resolveSlashCommandToken(token: string): SlashCommandSpec | null {
  const cleaned = token.trim().replace(/^\/+/, "").toLowerCase();
  if (!cleaned) return null;
  return TOKEN_LOOKUP.get(cleaned) ?? null;
}

export function resolvePartySubcommandToken(token: string): SlashSubcommandSpec | null {
  const cleaned = token.trim().toLowerCase();
  if (
    cleaned === "disband" ||
    cleaned === "invite" ||
    cleaned === "kick" ||
    cleaned === "leave"
  ) {
    return PARTY_SUB_BY_ID[cleaned];
  }
  return null;
}

export function getCommandAvailability(
  id: SlashCommandId,
  ctx: SlashCommandAvailabilityContext
): SlashCommandAvailability {
  if (id === "choice") {
    if (ctx.presentCharacterCount === 0) {
      return { available: false, reason: "Requires someone present" };
    }
    if (ctx.isEditingTurn) {
      return { available: false, reason: "Unavailable while editing" };
    }
  } else if (id === "event" || id === "look" || id === "wait") {
    if (ctx.isEditingTurn) {
      return { available: false, reason: "Unavailable while editing" };
    }
  } else if (id === "knock") {
    if (ctx.isEditingTurn) {
      return { available: false, reason: "Unavailable while editing" };
    }
    if (
      ctx.hasBlockedAdjacentExit === false ||
      (ctx.knockTargets && ctx.knockTargets.length === 0)
    ) {
      return { available: false, reason: "No locked adjacent doors nearby" };
    }
  } else if (id === "search") {
    if (ctx.isEditingTurn) {
      return { available: false, reason: "Unavailable while editing" };
    }
    const remaining = ctx.searchCooldownRemaining ?? 0;
    if (remaining > 0) {
      return {
        available: false,
        reason: `Room searched recently (${remaining} turn${remaining === 1 ? "" : "s"} remaining)`,
      };
    }
  } else if (id === "travel") {
    if (ctx.isEditingTurn) {
      return { available: false, reason: "Unavailable while editing" };
    }
    if (ctx.travelUnavailableReason) {
      return { available: false, reason: ctx.travelUnavailableReason };
    }
    if (ctx.travelDestinations && ctx.travelDestinations.length === 0) {
      return { available: false, reason: "No reachable fast-travel destinations" };
    }
  }
  return { available: true, reason: null };
}

export function getPartySubcommandAvailability(
  sub: PartySubcommandId,
  ctx: SlashCommandAvailabilityContext
): SlashCommandAvailability {
  if (sub === "disband" || sub === "kick" || sub === "leave") {
    if (!ctx.inPlayerParty) {
      return { available: false, reason: "Not in a party" };
    }
    return { available: true, reason: null };
  }
  if (ctx.presentCharacterCount === 0) {
    return { available: false, reason: "No characters present" };
  }
  if (ctx.eligiblePartyInviteCount === 0) {
    return { available: false, reason: "Everyone here is in party" };
  }
  return { available: true, reason: null };
}
