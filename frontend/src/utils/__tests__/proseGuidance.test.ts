import { describe, expect, it } from "vitest";
import { PROSE_GUIDANCE_MAX_CHARS } from "../mentions";
import { buildTurnSubmitPayload } from "../turnSubmitPayload";
import {
  appendStagedProseGuidanceHint,
  applyTopStagedProseGuidanceHints,
  buildAutoProseGuidanceEntries,
  canAddProseGuidanceEntry,
  cloneProseGuidanceEntries,
  combineProseGuidanceEntries,
  createProseGuidanceEntry,
  extractAppliedProseHintsForSend,
  extractInlineNarratorLineAtCursor,
  getMaxLengthForProseGuidanceRow,
  getProseGuidanceTotalChars,
  hasStagedProseGuidanceHint,
  joinProseGuidanceEntries,
  mergeProseGuidanceForSend,
  proseGuidanceEntriesFromSavedTurn,
  proseGuidanceEntriesFromText,
  pruneEmptyProseGuidanceEntries,
  stripAutoGuidanceLinesForEdit,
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

    // canAddProseGuidanceEntry respects the 1-char newline + >=1-char content floor
    expect(canAddProseGuidanceEntry([])).toBe(true);
    expect(canAddProseGuidanceEntry([c])).toBe(true);
    const at998 = createProseGuidanceEntry("x".repeat(PROSE_GUIDANCE_MAX_CHARS - 2));
    expect(canAddProseGuidanceEntry([at998])).toBe(true);
    expect(getMaxLengthForProseGuidanceRow([at998, c], c.id)).toBe(1);
    const at999 = createProseGuidanceEntry("x".repeat(PROSE_GUIDANCE_MAX_CHARS - 1));
    expect(canAddProseGuidanceEntry([at999])).toBe(false);
    const at1000 = createProseGuidanceEntry("x".repeat(PROSE_GUIDANCE_MAX_CHARS));
    expect(canAddProseGuidanceEntry([at1000])).toBe(false);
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
      "Third hint.",
    ]);
    expect(batch.addedCount).toBe(1);
    expect(batch.limitReached).toBe(true);
    expect(batch.nextEntries).toHaveLength(2);
    expect(batch.unfittedLines).toEqual([
      "Too long to fit remaining.",
      "Third hint.",
    ]);
    expect(getProseGuidanceTotalChars(batch.nextEntries)).toBeLessThanOrEqual(
      PROSE_GUIDANCE_MAX_CHARS
    );

    // Combined staged + inline inputText cap overflow refuses append without mutating entries
    const combinedInline = `@narrator: ${"b".repeat(12)}`;
    const overflowCombined = appendStagedProseGuidanceHint(
      nearCap,
      "Needs more room",
      combinedInline
    );
    expect(overflowCombined.status).toBe("limit_reached");
    expect(overflowCombined.nextEntries).toHaveLength(1);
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

    const trailingOnLine = "@nar hello";
    expect(stripMentionTriggerLine(trailingOnLine, 4)).toEqual({
      nextText: "hello",
      nextCursorPos: 0,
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

    const firstLineCase = "  @NARRATOR : Vary “pacing”.\nI step inside.";
    expect(extractInlineNarratorLineAtCursor(firstLineCase, 0)).toEqual({
      extracted: 'Vary "pacing".',
      nextText: "I step inside.",
      nextCursorPos: 0,
      wasNarratorLine: true,
    });

    const middleLine = "First.\n@narrator: Middle cue.\nLast.";
    expect(
      extractInlineNarratorLineAtCursor(middleLine, "First.\n@narrator: Mid".length)
    ).toEqual({
      extracted: "Middle cue.",
      nextText: "First.\nLast.",
      nextCursorPos: "First.\n".length,
      wasNarratorLine: true,
    });
  });

  it("merges staged entries and inline guidance in order while deduplicating and capping", () => {
    const staged = [
      createProseGuidanceEntry("Keep pacing brisk."),
      createProseGuidanceEntry("   "),
      createProseGuidanceEntry("Use “tactile” imagery."),
    ];
    const merged = mergeProseGuidanceForSend(
      staged,
      'keep pacing brisk.\nUse "tactile" imagery.\nGround sensory details.'
    );
    expect(merged).toBe(
      "Keep pacing brisk.\nUse “tactile” imagery.\nGround sensory details."
    );
    expect(mergeProseGuidanceForSend([], "   ")).toBeNull();

    const oversized = mergeProseGuidanceForSend(
      [createProseGuidanceEntry("a".repeat(PROSE_GUIDANCE_MAX_CHARS - 5))],
      "b".repeat(50)
    );
    expect(oversized?.length).toBe(PROSE_GUIDANCE_MAX_CHARS);
  });

  it("reconciles Auto Mode rows with manual rows, extracts send attribution, and strips auto lines on edit", () => {
    const autoEntries = buildAutoProseGuidanceEntries(
      [
        {
          hint_id: "mannerism:breath_exhale",
          category: "mannerism",
          label: "Breath & Sigh Tics (4x)",
          target_term: "Breath & Sigh Tics",
          hint_text: "Vary physical beats instead of breath cues.",
          severity: "high",
          trigger_reason: "3 of last 5 turns",
          guided_streak: 1,
        },
      ],
      new Set()
    );
    expect(autoEntries).toHaveLength(1);
    expect(autoEntries[0].source).toBe("auto");

    const manualRes = appendStagedProseGuidanceHint(
      [],
      "Vary imagery instead of reusing 'static hummed'.",
      "",
      {
        hintId: "phrase:static_hummed",
        category: "phrase",
        targetTerm: "static hummed",
        label: "'static hummed' (4x)",
      }
    );
    expect(manualRes.status).toBe("added");

    const promoted = createProseGuidanceEntry("Custom edited breath cue", {
      source: "manual",
      diagnosticHintId: "mannerism:breath_exhale",
      category: "mannerism",
      targetTerm: "Breath & Sigh Tics",
      label: "Breath & Sigh Tics",
    });
    const combined = combineProseGuidanceEntries(autoEntries, [
      ...manualRes.nextEntries,
      promoted,
    ]);
    expect(combined).toHaveLength(2);
    expect(combined.every((e) => e.source === "manual")).toBe(true);

    const applied = extractAppliedProseHintsForSend(
      combineProseGuidanceEntries(autoEntries, manualRes.nextEntries)
    );
    expect(applied.map((a) => `${a.source}:${a.hint_id}`)).toEqual([
      "auto:mannerism:breath_exhale",
      "manual:phrase:static_hummed",
    ]);
    expect(applied.every((a) => a.avoided_on_turn === null)).toBe(true);

    const stripped = stripAutoGuidanceLinesForEdit(
      "Vary physical beats instead of breath cues.\nKeep dialogue terse.",
      applied
    );
    expect(stripped).toBe("Keep dialogue terse.");

    // buildTurnSubmitPayload strips spoofed avoided_on_turn and omits hints when guidance is empty
    const payload = buildTurnSubmitPayload(
      {
        userMessage: "Hello",
        diceMode: "auto",
        appliedProseHints: [
          { ...applied[0], avoided_on_turn: true },
        ],
      },
      "t0",
      null,
      "Vary physical beats."
    );
    expect(payload.applied_prose_hints).toHaveLength(1);
    expect(payload.applied_prose_hints![0].avoided_on_turn).toBeNull();

    const emptyGuidancePayload = buildTurnSubmitPayload(
      {
        userMessage: "Hello",
        diceMode: "auto",
        appliedProseHints: [applied[0]],
      },
      "t0",
      null,
      null
    );
    expect(emptyGuidancePayload.applied_prose_hints).toBeUndefined();

    // proseGuidanceEntriesFromSavedTurn restores manual diagnostic attribution (including >200-char truncated lines)
    // while consuming each matched record at most once for duplicate lines
    const longEditedHint =
      "Vary physical beats instead of repeating breath cues; keep dialogue crisp, concrete, and reactive to room lighting and nearby sounds across every exchange without stalling the scene momentum at all " +
      "plus extra trailing specificity beyond two hundred chars.";
    expect(longEditedHint.length).toBeGreaterThan(200);
    const hydratedEdit = proseGuidanceEntriesFromSavedTurn(
      `Vary imagery instead of reusing 'static hummed'.\nVary imagery instead of reusing 'static hummed'.\n${longEditedHint}\nFreeform line.`,
      [
        {
          hint_id: "phrase:static_hummed",
          category: "phrase",
          target_term: "static hummed",
          label: "'static hummed' (4x)",
          hint_text: "Vary imagery instead of reusing 'static hummed'.",
          source: "manual",
          avoided_on_turn: true,
        },
        {
          hint_id: "mannerism:breath_exhale",
          category: "mannerism",
          target_term: "Breath & Sigh Tics",
          label: "Breath & Sigh Tics",
          hint_text: longEditedHint.slice(0, 200),
          source: "manual",
          avoided_on_turn: false,
        },
        {
          hint_id: "opener:she_felt",
          category: "opener",
          target_term: "she felt",
          label: "Opener 'she felt'",
          hint_text: "Auto hint that should be ignored",
          source: "auto",
          avoided_on_turn: true,
        },
      ]
    );
    expect(hydratedEdit).toHaveLength(4);
    expect(hydratedEdit[0].diagnosticHintId).toBe("phrase:static_hummed");
    expect(hydratedEdit[0].category).toBe("phrase");
    expect(hydratedEdit[0].targetTerm).toBe("static hummed");
    expect(hydratedEdit[0].label).toBe("'static hummed' (4x)");
    // Duplicate line must not consume the same record twice
    expect(hydratedEdit[1].diagnosticHintId).toBeUndefined();
    // >200-char manual line matches truncated 200-char hint_text
    expect(hydratedEdit[2].diagnosticHintId).toBe("mannerism:breath_exhale");
    expect(hydratedEdit[2].category).toBe("mannerism");
    expect(hydratedEdit[3].diagnosticHintId).toBeUndefined();

    // Auto entries preserve scoped_actor_ids while Manual entries emit empty scoped_actor_ids
    const scopedAutos = buildAutoProseGuidanceEntries([
      {
        hint_id: "phrase:tote_bag",
        category: "phrase",
        label: "'tote bag' (4x)",
        target_term: "tote bag",
        hint_text: "Give 'tote bag' a rest on this beat.",
        severity: "medium",
        trigger_reason: "4 of last 6 turns",
        guided_streak: 0,
        scoped_actor_ids: ["char_lilly"],
        is_character_card_term: true,
      },
    ]);
    expect(scopedAutos[0].scopedActorIds).toEqual(["char_lilly"]);
    expect(scopedAutos[0].isCharacterCardTerm).toBe(true);
    const extractedScoped = extractAppliedProseHintsForSend([
      scopedAutos[0],
      {
        id: "manual_1",
        text: "Manual line",
        source: "manual",
        diagnosticHintId: "phrase:manual_note",
        category: "phrase",
        targetTerm: "manual note",
        scopedActorIds: ["char_stale_should_ignore"],
      },
    ]);
    expect(extractedScoped[0].scoped_actor_ids).toEqual(["char_lilly"]);
    expect(extractedScoped[1].scoped_actor_ids).toEqual([]);
  });
});
