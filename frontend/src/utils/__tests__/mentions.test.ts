import { describe, it, expect } from "vitest";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  appendNarratorGuidanceHint,
  buildMentionPickerItems,
  decomposeClientUserMessage,
  extractClientNarratorGuidance,
  formatNarratorGuidanceLines,
  hasNarratorGuidanceHint,
  normalizeQuotes,
  parseWhisperContent,
  stripNarratorGuidanceLines,
} from "../mentions";
import { CharacterRecord } from "../../types";

const mockCharacters: CharacterRecord[] = [
  {
    id: "char_elena",
    name: "Elena",
    tagline: "Ace Pilot",
    physical_appearance: "Tall, sharp eyes",
    core_persona: "Veteran spacer",
    initial_message: "Ready to fly.",
    world_id: "world_1",
    version: 1,
    tags: [],
    creator: "system",
    creator_notes: "",
    portraits: {},
    gallery: [],
    inventory: [],
    baseline_psyche: {
      mood_label: "calm",
      valence: 0.2,
      arousal: 0.1,
      core_drive: "protect crew",
      core_fear: "failure",
      default_want: "keep flying",
      default_plan: "survive",
    },
    memory_shards: [],
    voice_anchors: [],
    created_at: "2026-01-01T00:00:00Z",
  },
  {
    id: "char_jax",
    name: "Jax",
    tagline: "Street Fixer",
    physical_appearance: "Leather jacket, cybernetic arm",
    core_persona: "Underworld informant",
    initial_message: "What do you need?",
    world_id: "world_1",
    version: 1,
    tags: [],
    creator: "system",
    creator_notes: "",
    portraits: {},
    gallery: [],
    inventory: [],
    baseline_psyche: {
      mood_label: "alert",
      valence: -0.1,
      arousal: 0.4,
      core_drive: "profit",
      core_fear: "entrapment",
      default_want: "stay ahead",
      default_plan: "survive",
    },
    memory_shards: [],
    voice_anchors: [],
    created_at: "2026-01-01T00:00:00Z",
  },
];

describe("mentions utility", () => {
  it("normalizes curly/smart double and single quotes to standard quotes", () => {
    const raw = `“Watch out!” ‘Listen closely’ «Beware»`;
    const normalized = normalizeQuotes(raw);
    expect(normalized).toBe(`"Watch out!" 'Listen closely' "Beware"`);
  });

  it("parses mixed dialogue and sensory whispers correctly", () => {
    const content = `"Look out!" You hear me shout as I sprint past. "Get down!"`;
    const { speech, sensory } = parseWhisperContent(content);
    expect(speech).toEqual(["Look out!", "Get down!"]);
    expect(sensory).toEqual(["You hear me shout as I sprint past."]);
  });

  it("handles whispers with sensory-only content", () => {
    const content = `You notice a strange hum coming from the vents.`;
    const { speech, sensory } = parseWhisperContent(content);
    expect(speech).toEqual([]);
    expect(sensory).toEqual(["You notice a strange hum coming from the vents."]);
  });

  it("handles whispers with speech-only content", () => {
    const content = `"Don't look now, but we are being followed."`;
    const { speech, sensory } = parseWhisperContent(content);
    expect(speech).toEqual(["Don't look now, but we are being followed."]);
    expect(sensory).toEqual([]);
  });

  it("decomposes user message into public text and scoped whispers", () => {
    const raw = `We carefully open the airlock doors.
@Elena: "Look out!" You hear me shout as I run.
@Jax: You smell burning copper in the wiring.`;

    // Elena is present in current room, Jax is remote (comms)
    const decomposed = decomposeClientUserMessage(raw, mockCharacters, ["char_elena"]);

    expect(decomposed.public_text).toBe("We carefully open the airlock doors.");
    expect(decomposed.whispers).toHaveLength(2);

    const elenaWhisper = decomposed.whispers_by_character_id["char_elena"];
    expect(elenaWhisper).toBeDefined();
    expect(elenaWhisper.target_scope).toBe("local");
    expect(elenaWhisper.speech_parts).toEqual(["Look out!"]);
    expect(elenaWhisper.sensory_parts).toEqual(["You hear me shout as I run."]);

    const jaxWhisper = decomposed.whispers_by_character_id["char_jax"];
    expect(jaxWhisper).toBeDefined();
    expect(jaxWhisper.target_scope).toBe("remote");
    expect(jaxWhisper.speech_parts).toEqual([]);
    expect(jaxWhisper.sensory_parts).toEqual(["You smell burning copper in the wiring."]);
  });

  it("strictly enforces that @Character Name: must be the first string in a line", () => {
    const raw = `We walk into the room and I whisper to @Elena: Don't shoot yet.`;
    const decomposed = decomposeClientUserMessage(raw, mockCharacters, ["char_elena"]);

    // Since @Elena: is NOT the first string in the line, it is treated as regular public dialogue/action
    expect(decomposed.public_text).toBe(`We walk into the room and I whisper to @Elena: Don't shoot yet.`);
    expect(decomposed.whispers).toHaveLength(0);
  });

  it("extracts @narrator: lines case-insensitively with precedence over a character named Narrator", () => {
    const narratorNamedChar: CharacterRecord = {
      ...mockCharacters[0],
      id: "char_narrator",
      name: "Narrator",
    };
    const raw = [
      "I open the hatch carefully.",
      "@NARRATOR: Stop repeating tapping fingers.",
      '@Elena: "Cover me."',
      "  @narrator : Keep dialogue terse.",
      "@narrator:   ",
    ].join("\n");

    const extracted = extractClientNarratorGuidance(raw);
    expect(extracted.cleanText).toBe('I open the hatch carefully.\n@Elena: "Cover me."');
    expect(extracted.proseGuidance).toBe(
      "Stop repeating tapping fingers.\nKeep dialogue terse."
    );
    expect(extracted.narratorLines).toHaveLength(3);

    const decomposed = decomposeClientUserMessage(
      raw,
      [narratorNamedChar, ...mockCharacters],
      ["char_elena", "char_narrator"]
    );
    expect(decomposed.public_text).toBe("I open the hatch carefully.");
    expect(decomposed.whispers).toHaveLength(1);
    expect(decomposed.whispers[0].character_id).toBe("char_elena");
    expect(decomposed.prose_guidance).toBe(
      "Stop repeating tapping fingers.\nKeep dialogue terse."
    );
    expect(decomposed.narrator_lines).toHaveLength(3);

    expect(formatNarratorGuidanceLines("Line one\n\nLine two")).toBe(
      "@narrator: Line one\n@narrator: Line two"
    );
    expect(stripNarratorGuidanceLines(raw)).toBe(
      'I open the hatch carefully.\n@Elena: "Cover me."'
    );
  });

  it("builds mention picker items with @narrator pinned in whisper and narrator_only modes", () => {
    const whisperAll = buildMentionPickerItems(mockCharacters, "", "whisper");
    expect(whisperAll[0]).toEqual({ kind: "narrator" });
    expect(whisperAll).toHaveLength(3);

    const whisperFiltered = buildMentionPickerItems(mockCharacters, "nar", "whisper");
    expect(whisperFiltered).toEqual([{ kind: "narrator" }]);

    const soloRoom = buildMentionPickerItems([], "", "whisper");
    expect(soloRoom).toEqual([{ kind: "narrator" }]);

    const narratorOnly = buildMentionPickerItems(mockCharacters, "", "narrator_only");
    expect(narratorOnly).toEqual([{ kind: "narrator" }]);

    const partyInvite = buildMentionPickerItems(mockCharacters, "", "party_invite");
    expect(partyInvite.every((item) => item.kind === "character")).toBe(true);
  });

  it("appends @narrator hints idempotently while preserving commands, whispers, and the 1000-char cap", () => {
    const first = appendNarratorGuidanceHint("", "Vary sentence openers.");
    expect(first).toEqual({
      status: "added",
      nextText: "@narrator: Vary sentence openers.",
    });
    expect(hasNarratorGuidanceHint(first.nextText, "Vary sentence openers.")).toBe(true);

    const dup = appendNarratorGuidanceHint(first.nextText, "@narrator: vary sentence openers.");
    expect(dup).toEqual({ status: "duplicate", nextText: first.nextText });

    const mixed = appendNarratorGuidanceHint(
      '/narrate Rain hammers the dock.\n@Elena: "Move fast."',
      "Avoid repeating heavy silence cues."
    );
    expect(mixed.status).toBe("added");
    expect(mixed.nextText).toBe(
      '/narrate Rain hammers the dock.\n@Elena: "Move fast."\n@narrator: Avoid repeating heavy silence cues.'
    );

    const nearFull = `@narrator: ${"x".repeat(PROSE_GUIDANCE_MAX_CHARS - 5)}`;
    const overflow = appendNarratorGuidanceHint(nearFull, "Extra hint that overflows limit.");
    expect(overflow).toEqual({ status: "limit_reached", nextText: nearFull });

    // Exact 1000-character boundary succeeds; 1001 fails without mutating existing guidance lines
    const baseLen = PROSE_GUIDANCE_MAX_CHARS - 11;
    const baseWithExisting = `@narrator: Keep focus.\n@narrator: ${"z".repeat(baseLen - "Keep focus.\n".length)}`;
    const exactTenCharHint = "1234567890";
    const atCap = appendNarratorGuidanceHint(baseWithExisting, exactTenCharHint);
    expect(atCap.status).toBe("added");
    expect(atCap.nextText).toContain("@narrator: Keep focus.");
    expect(extractClientNarratorGuidance(atCap.nextText).proseGuidance?.length).toBe(
      PROSE_GUIDANCE_MAX_CHARS
    );

    const overByOne = appendNarratorGuidanceHint(atCap.nextText, "a");
    expect(overByOne).toEqual({ status: "limit_reached", nextText: atCap.nextText });

    // Curly-quote duplicate detection & blank-hint noop
    const withCurly = appendNarratorGuidanceHint(
      `@narrator: Avoid repeating “heavy silence” cues.`,
      'Avoid repeating "heavy silence" cues.'
    );
    expect(withCurly).toEqual({
      status: "duplicate",
      nextText: `@narrator: Avoid repeating “heavy silence” cues.`,
    });
    expect(appendNarratorGuidanceHint("@narrator: Keep it crisp.", "   ")).toEqual({
      status: "duplicate",
      nextText: "@narrator: Keep it crisp.",
    });
  });
});
