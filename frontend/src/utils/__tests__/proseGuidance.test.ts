import { describe, expect, it } from "vitest";
import { PROSE_GUIDANCE_MAX_CHARS } from "../mentions";
import {
  appendStagedProseGuidanceHint,
  applyTopStagedProseGuidanceHints,
  cloneProseGuidanceEntries,
  createProseGuidanceEntry,
  extractInlineNarratorLineAtCursor,
  getMaxLengthForProseGuidanceRow,
  getProseGuidanceTotalChars,
  hasStagedProseGuidanceHint,
  joinProseGuidanceEntries,
  mergeProseGuidanceForSend,
  proseGuidanceEntriesFromText,
  pruneEmptyProseGuidanceEntries,
  stripMentionTriggerLine,
} from "../proseGuidance";

describe("proseGuidance pure helpers", () => {
  it("hydrates, clones, prunes, and joins entries with newline-aware budget", () => {
    const hydrated = proseGuidanceEntriesFromText(
      "  Keep imagery concrete.\n\nVary sentence openers.  "
    );
    expect(hydrated).toHaveLength(2);
    expect(hydrated[0].text).toBe("Keep imagery concrete.");
    expect(hydrated[1].text).toBe("Vary sentence openers.");

    const withBlank = [...hydrated, createProseGuidanceEntry("   ")];
    const pruned = pruneEmptyProseGuidanceEntries(withBlank);
    expect(pruned).toHaveLength(2);

    const cloned = cloneProseGuidanceEntries(pruned);
    expect(cloned).toEqual(pruned);
    expect(cloned[0]).not.toBe(pruned[0]);

    expect(joinProseGuidanceEntries(withBlank)).toBe(
      "Keep imagery concrete.\nVary sentence openers."
    );
    expect(getProseGuidanceTotalChars(withBlank)).toBe(
      "Keep imagery concrete.\nVary sentence openers.".length
    );
  });

  it("calculates exact remaining row maxLength accounting for newline separators", () => {
    const a = createProseGuidanceEntry("Alpha"); // 5 chars
    const b = createProseGuidanceEntry("Beta"); // 4 chars
    const c = createProseGuidanceEntry("");

    expect(getMaxLengthForProseGuidanceRow([a], a.id)).toBe(
      PROSE_GUIDANCE_MAX_CHARS
    );
    // Other row "Alpha" (5) + separator "\n" (1) => 994 remaining
    expect(getMaxLengthForProseGuidanceRow([a, b], b.id)).toBe(
      PROSE_GUIDANCE_MAX_CHARS - 5 - 1
    );
    // Editing c alongside "Alpha" (5) + "Beta" (4) + 1 separator between a&b + 1 separator before c => 989
    expect(getMaxLengthForProseGuidanceRow([a, b, c], c.id)).toBe(
      PROSE_GUIDANCE_MAX_CHARS - (5 + 1 + 4) - 1
    );
  });

  it("checks duplicates and appends hints across staged entries and inline @narrator: text", () => {
    const staged = [createProseGuidanceEntry("Keep dialogue crisp.")];
    const inline = "I duck behind the crate.\n@narrator: Avoid breath clichés.";

    expect(
      hasStagedProseGuidanceHint(staged, "keep dialogue crisp.", inline)
    ).toBe(true);
    expect(
      hasStagedProseGuidanceHint(staged, "avoid breath clichés.", inline)
    ).toBe(true);
    expect(
      hasStagedProseGuidanceHint(staged, "Describe the rain.", inline)
    ).toBe(false);

    const dup = appendStagedProseGuidanceHint(
      staged,
      "@narrator: Keep dialogue crisp."
    );
    expect(dup.status).toBe("duplicate");
    expect(dup.nextEntries).toHaveLength(1);

    const nearCap = [
      createProseGuidanceEntry("x".repeat(PROSE_GUIDANCE_MAX_CHARS - 15)),
    ];
    const batch = applyTopStagedProseGuidanceHints(nearCap, [
      "Keep crisp.", // 11 chars + 1 newline = 12 <= 15 -> fits
      "Too long to fit remaining.", // overflows -> limit_reached
    ]);
    expect(batch.addedCount).toBe(1);
    expect(batch.limitReached).toBe(true);
    expect(batch.nextEntries).toHaveLength(2);
    expect(getProseGuidanceTotalChars(batch.nextEntries)).toBeLessThanOrEqual(
      PROSE_GUIDANCE_MAX_CHARS
    );
  });

  it("strips @... mention triggers cleanly on single and multi-line prompts", () => {
    expect(stripMentionTriggerLine("@nar", 4)).toEqual({
      nextText: "",
      nextCursorPos: 0,
    });

    const multiLast = "I scan the bay.\n@nar";
    expect(stripMentionTriggerLine(multiLast, multiLast.length)).toEqual({
      nextText: "I scan the bay.",
      nextCursorPos: "I scan the bay.".length,
    });

    const multiMid = "Line one.\n@nar\nLine three.";
    expect(stripMentionTriggerLine(multiMid, "Line one.\n@nar".length)).toEqual({
      nextText: "Line one.\nLine three.",
      nextCursorPos: "Line one.\n".length,
    });
  });

  it("extracts non-empty @narrator: lines at cursor and leaves empty @narrator: lines untouched", () => {
    const emptyLine = "I listen closely.\n@narrator:   ";
    const emptyRes = extractInlineNarratorLineAtCursor(
      emptyLine,
      emptyLine.length
    );
    expect(emptyRes.wasNarratorLine).toBe(true);
    expect(emptyRes.extracted).toBeNull();
    expect(emptyRes.nextText).toBe(emptyLine);

    const validLine = "I listen closely.\n@narrator: Keep tension tight.";
    const validRes = extractInlineNarratorLineAtCursor(
      validLine,
      validLine.length
    );
    expect(validRes.wasNarratorLine).toBe(true);
    expect(validRes.extracted).toBe("Keep tension tight.");
    expect(validRes.nextText).toBe("I listen closely.");

    const plainLine = "I listen closely.";
    expect(extractInlineNarratorLineAtCursor(plainLine, 5)).toEqual({
      extracted: null,
      nextText: plainLine,
      nextCursorPos: 5,
      wasNarratorLine: false,
    });
  });

  it("merges staged entries and inline guidance in order while deduplicating and capping", () => {
    const staged = [
      createProseGuidanceEntry("Keep pacing brisk."),
      createProseGuidanceEntry("   "),
    ];
    const merged = mergeProseGuidanceForSend(
      staged,
      "keep pacing brisk.\nGround sensory details."
    );
    expect(merged).toBe("Keep pacing brisk.\nGround sensory details.");
    expect(mergeProseGuidanceForSend([], "   ")).toBeNull();
  });
});
