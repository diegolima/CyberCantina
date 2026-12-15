import {
  CharacterRecord,
  CharacterWhisper,
  DecomposedUserMessage,
  MentionTargetScope,
} from "../types";

export const PROSE_GUIDANCE_MAX_CHARS = 1000;

const SMART_DOUBLE_QUOTES = ["“", "”", "„", "‟", "«", "»"];
const SMART_SINGLE_QUOTES = ["‘", "’", "‚", "‛"];
const MENTION_LINE_RE = /^@([^:\n]+?)\s*:\s*(.*)$/;
const NARRATOR_LINE_RE = /^[ \t]*@narrator[ \t]*:(.*)$/i;

export type MentionPickerMode =
  | "whisper"
  | "narrator_only"
  | "party_invite"
  | "party_kick";

export type MentionPickerItem =
  | { kind: "narrator" }
  | { kind: "character"; character: CharacterRecord };

export interface ExtractedClientNarratorGuidance {
  cleanText: string;
  proseGuidance: string | null;
  narratorLines: string[];
}

export function normalizeQuotes(text: string): string {
  if (!text) return "";
  let res = text;
  for (const q of SMART_DOUBLE_QUOTES) {
    res = res.replaceAll(q, '"');
  }
  for (const q of SMART_SINGLE_QUOTES) {
    res = res.replaceAll(q, "'");
  }
  return res;
}

export function buildMentionPickerItems(
  characters: readonly CharacterRecord[],
  filterText: string,
  mode: MentionPickerMode = "whisper"
): MentionPickerItem[] {
  const cleanFilter = filterText.trim().toLowerCase();
  const matchesNarrator =
    !cleanFilter ||
    "narrator".includes(cleanFilter) ||
    "prose guidance".includes(cleanFilter);

  if (mode === "narrator_only") {
    return matchesNarrator ? [{ kind: "narrator" }] : [];
  }

  const charItems: MentionPickerItem[] = characters
    .filter((c) => {
      if (!cleanFilter) return true;
      return (
        c.name.toLowerCase().includes(cleanFilter) ||
        Boolean(c.tagline && c.tagline.toLowerCase().includes(cleanFilter))
      );
    })
    .map((character) => ({ kind: "character", character }));

  if (mode === "whisper" && matchesNarrator) {
    return [{ kind: "narrator" }, ...charItems];
  }
  return charItems;
}

export function extractClientNarratorGuidance(
  rawText: string
): ExtractedClientNarratorGuidance {
  if (!rawText) {
    return { cleanText: "", proseGuidance: null, narratorLines: [] };
  }

  const keptLines: string[] = [];
  const narratorLines: string[] = [];
  const guidanceParts: string[] = [];

  for (const rawLine of rawText.split("\n")) {
    const line = normalizeQuotes(rawLine);
    const narrMatch = line.match(NARRATOR_LINE_RE);
    if (narrMatch) {
      narratorLines.push(rawLine);
      const trimmed = narrMatch[1].trim();
      if (trimmed) {
        guidanceParts.push(trimmed);
      }
      continue;
    }
    keptLines.push(rawLine);
  }

  const cleanText = keptLines.join("\n").trim();
  const merged = guidanceParts
    .join("\n")
    .trim()
    .slice(0, PROSE_GUIDANCE_MAX_CHARS)
    .trim();

  return {
    cleanText,
    proseGuidance: merged || null,
    narratorLines,
  };
}

export function formatNarratorGuidanceLines(guidance: string): string {
  if (!guidance) return "";
  return guidance
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => `@narrator: ${line}`)
    .join("\n");
}

export function stripNarratorGuidanceLines(rawText: string): string {
  return extractClientNarratorGuidance(rawText).cleanText;
}

export type AppendNarratorHintStatus = "added" | "duplicate" | "limit_reached";

export function normalizeNarratorHintText(hintText: string): string {
  const collapsed = normalizeQuotes(hintText || "")
    .replace(/\s+/g, " ")
    .trim();
  const stripped = collapsed.replace(/^@narrator\s*:\s*/i, "").trim();
  return stripped;
}

export function hasNarratorGuidanceHint(
  rawText: string,
  hintText: string
): boolean {
  const normalizedHint = normalizeNarratorHintText(hintText).toLowerCase();
  if (!normalizedHint || !rawText) return false;
  const { proseGuidance } = extractClientNarratorGuidance(rawText);
  if (!proseGuidance) return false;
  return proseGuidance
    .split("\n")
    .some((line) => normalizeNarratorHintText(line).toLowerCase() === normalizedHint);
}

export function appendNarratorGuidanceHint(
  rawText: string,
  hintText: string
): { nextText: string; status: AppendNarratorHintStatus } {
  const normalizedHint = normalizeNarratorHintText(hintText);
  if (!normalizedHint) {
    return { nextText: rawText, status: "duplicate" };
  }
  if (hasNarratorGuidanceHint(rawText, normalizedHint)) {
    return { nextText: rawText, status: "duplicate" };
  }
  const { proseGuidance } = extractClientNarratorGuidance(rawText);
  const existingLen = proseGuidance ? proseGuidance.length : 0;
  const addedLen = (existingLen > 0 ? 1 : 0) + normalizedHint.length;
  if (existingLen + addedLen > PROSE_GUIDANCE_MAX_CHARS) {
    return { nextText: rawText, status: "limit_reached" };
  }
  const line = `@narrator: ${normalizedHint}`;
  const trimmedEnd = rawText.replace(/\s+$/, "");
  return {
    nextText: trimmedEnd ? `${trimmedEnd}\n${line}` : line,
    status: "added",
  };
}

export function parseWhisperContent(content: string): { speech: string[]; sensory: string[] } {
  const normalized = normalizeQuotes(content).trim();
  if (!normalized) {
    return { speech: [], sensory: [] };
  }

  const speeches: string[] = [];
  const sensory: string[] = [];

  const parts = normalized.split('"');
  for (let idx = 0; idx < parts.length; idx++) {
    const part = parts[idx].trim();
    if (!part) continue;
    if (idx % 2 === 1) {
      speeches.push(part);
    } else {
      const cleaned = part.replace(/^[,;:\s]+|[,;:\s]+$/g, "").trim();
      if (cleaned) {
        sensory.push(cleaned);
      }
    }
  }

  return { speech: speeches, sensory };
}

export const MAX_REMOTE_COMMS_TARGETS_PER_TURN = 3;

function toIdSet(
  ids?: ReadonlySet<string> | readonly string[]
): ReadonlySet<string> {
  if (!ids) return new Set();
  return ids instanceof Set ? ids : new Set(ids);
}

/**
 * Whisper `@` picker roster: off-site characters are only offered when remote comms are enabled,
 * except adjacent threshold occupants/visitors who can always be addressed through the door.
 */
export function selectWhisperPickerCharacters(
  remoteCommsEnabled: boolean,
  allCampaignCharacters: CharacterRecord[],
  presentCharacters: CharacterRecord[],
  adjacentThresholdIds?: ReadonlySet<string> | readonly string[]
): CharacterRecord[] {
  if (remoteCommsEnabled) return allCampaignCharacters;
  const thresholdSet = toIdSet(adjacentThresholdIds);
  if (thresholdSet.size === 0) return presentCharacters;
  const presentIds = new Set(presentCharacters.map((c) => c.id));
  const extraThreshold = allCampaignCharacters.filter(
    (c) => thresholdSet.has(c.id) && !presentIds.has(c.id)
  );
  return extraThreshold.length > 0
    ? [...presentCharacters, ...extraThreshold]
    : presentCharacters;
}

export interface DecomposeClientUserMessageOptions {
  allowRemote?: boolean;
  thresholdCharacterIds?: ReadonlySet<string> | readonly string[];
}

export function decomposeClientUserMessage(
  rawText: string,
  characters: CharacterRecord[],
  presentCharacterIds?: string[],
  options?: DecomposeClientUserMessageOptions
): DecomposedUserMessage {
  if (!rawText || !rawText.trim()) {
    return {
      raw_message: rawText || "",
      public_text: "",
      whispers: [],
      whispers_by_character_id: {},
      remote_whispers: [],
      prose_guidance: null,
      narrator_lines: [],
    };
  }

  const charLookup: Record<string, CharacterRecord> = {};
  for (const c of characters) {
    charLookup[c.name.trim().toLowerCase()] = c;
  }

  const presentSet = new Set(presentCharacterIds ?? characters.map((c) => c.id));
  const thresholdSet = toIdSet(options?.thresholdCharacterIds);
  const publicLines: string[] = [];
  const whispersDict: Record<string, CharacterWhisper> = {};
  const order: string[] = [];
  const narratorLines: string[] = [];
  const guidanceParts: string[] = [];

  for (const rawLine of rawText.split("\n")) {
    const line = normalizeQuotes(rawLine);
    const narrMatch = line.match(NARRATOR_LINE_RE);
    if (narrMatch) {
      narratorLines.push(rawLine);
      const trimmed = narrMatch[1].trim();
      if (trimmed) {
        guidanceParts.push(trimmed);
      }
      continue;
    }

    const match = line.match(MENTION_LINE_RE);
    if (match) {
      const candName = match[1].trim().toLowerCase();
      if (candName === "narrator") {
        narratorLines.push(rawLine);
        const trimmed = match[2].trim();
        if (trimmed) {
          guidanceParts.push(trimmed);
        }
        continue;
      }
      const targetChar = charLookup[candName];
      if (targetChar) {
        const isLocal = presentSet.has(targetChar.id);
        const allowRemote = options?.allowRemote ?? true;
        const isThreshold = thresholdSet.has(targetChar.id);
        if (!isLocal && !allowRemote && !isThreshold) {
          publicLines.push(rawLine);
          continue;
        }
        const content = match[2];
        const { speech, sensory } = parseWhisperContent(content);
        const scope: MentionTargetScope = isLocal ? "local" : "remote";

        if (!whispersDict[targetChar.id]) {
          whispersDict[targetChar.id] = {
            character_id: targetChar.id,
            character_name: targetChar.name,
            target_scope: scope,
            raw_lines: [rawLine],
            speech_parts: speech,
            sensory_parts: sensory,
          };
          order.push(targetChar.id);
        } else {
          const existing = whispersDict[targetChar.id];
          existing.raw_lines.push(rawLine);
          existing.speech_parts.push(...speech);
          existing.sensory_parts.push(...sensory);
        }
        continue;
      }
    }
    publicLines.push(rawLine);
  }

  const whispers = order.map((id) => whispersDict[id]);
  const remoteWhispers = whispers.filter((w) => w.target_scope === "remote");
  const mergedGuidance = guidanceParts
    .join("\n")
    .trim()
    .slice(0, PROSE_GUIDANCE_MAX_CHARS)
    .trim();

  return {
    raw_message: rawText,
    public_text: publicLines.join("\n").trim(),
    whispers,
    whispers_by_character_id: whispersDict,
    remote_whispers: remoteWhispers,
    prose_guidance: mergedGuidance || null,
    narrator_lines: narratorLines,
  };
}
