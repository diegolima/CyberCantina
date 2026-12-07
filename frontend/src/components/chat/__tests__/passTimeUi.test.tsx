import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { TurnNodeRecord } from "../../../types";
import { PassTimeDrawer } from "../composer/PassTimeDrawer";
import {
  buildUntilMorningWaitSpec,
  computeDefaultCustomUntilTarget,
  evaluateCustomDuration,
  evaluateCustomUntilTarget,
  formatWaitDurationCompact,
  formatWaitUserMessage,
} from "../composer/passTimeHelpers";
import {
  inferNarratorTurnOptions,
  resolveReplayWaitDurationMinutes,
} from "../stage/chatStageHelpers";

function makeAdvanceTurn(userMessage: string, lockedMinutes?: number | null): TurnNodeRecord {
  return {
    id: "turn-adv",
    campaign_id: "camp-1",
    parent_turn_id: "turn-root",
    depth_index: 1,
    user_message: userMessage,
    actor_id: "__narrator__",
    raw_prose: "Minutes pass.",
    cognition: {
      feeling: "Objective / Detached",
      recall: "",
      want: "Observe",
      plan: "Describe",
      valence: 0,
      arousal: 0,
    },
    pre_turn: {
      user_sentiment: "objective",
      subtext_interpretation: "Depict time",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        relevant_modifier: 0,
        difficulty_class: 12,
      },
      locked_elapsed_minutes: lockedMinutes ?? null,
    },
    world_snapshot: {
      turn_id: "turn-adv",
      world_timestamp: "2094-11-15 08:00",
      campaign_elapsed_minutes: 60,
      active_location_id: "loc-1",
      scene_flags: [],
      visited_location_ids: ["loc-1"],
      revealed_lore_ids: [],
    },
    character_state: {
      turn_id: "turn-adv",
      character_id: "char-1",
      current_location_id: "loc-1",
      mood_label: "Neutral",
      valence: 0,
      arousal: 0,
      active_want: "",
      active_plan: "",
      relationship_notes: {},
      equipped: [],
      inventory: [],
    },
    recalled_items: [],
    created_at: "2026-12-07T10:00:00Z",
  };
}

describe("Pass Time helpers & drawer UI", () => {
  it("formats compact durations and resolves Until Morning on canonical vs custom clocks", () => {
    expect(formatWaitDurationCompact(5)).toBe("5m");
    expect(formatWaitDurationCompact(90)).toBe("1h 30m");
    expect(formatWaitDurationCompact(1500)).toBe("1d 1h");

    const before8 = buildUntilMorningWaitSpec("2094-11-14 06:15");
    expect(before8.isCanonical).toBe(true);
    expect(before8.targetWorldTimestamp).toBe("2094-11-14 08:00");
    expect(before8.deltaMinutes).toBe(105);

    const after8 = buildUntilMorningWaitSpec("2094-11-14 23:15");
    expect(after8.isCanonical).toBe(true);
    expect(after8.targetWorldTimestamp).toBe("2094-11-15 08:00");
    expect(after8.deltaMinutes).toBe(525);

    const custom = buildUntilMorningWaitSpec("Cycle 42");
    expect(custom.isCanonical).toBe(false);
    expect(custom.customText).toBe("wait until morning");
  });

  it("computes default Custom Until target across midnight and validates bounds", () => {
    const defMidnight = computeDefaultCustomUntilTarget("2094-11-14 23:15");
    expect(defMidnight.date).toBe("2094-11-15");
    expect(defMidnight.time).toBe("00:00");
    expect(defMidnight.minDate).toBe("2094-11-14");

    const validEval = evaluateCustomUntilTarget(
      "2094-11-14 23:15",
      "2094-11-15",
      "08:00"
    );
    expect(validEval.valid).toBe(true);
    expect(validEval.deltaMinutes).toBe(525);
    expect(validEval.previewLabel).toBe("→ 2094-11-15 08:00 (+8h 45m)");

    const pastToday = evaluateCustomUntilTarget(
      "2094-11-14 14:30",
      "2094-11-14",
      "14:00"
    );
    expect(pastToday.valid).toBe(false);
    expect(pastToday.canQuickUseTomorrow).toBe(true);
    expect(pastToday.tomorrowDate).toBe("2094-11-15");

    const tooFar = evaluateCustomUntilTarget(
      "2094-11-14 14:30",
      "2095-01-14",
      "14:30"
    );
    expect(tooFar.valid).toBe(false);
    expect(tooFar.error).toContain("30 days");
  });

  it("evaluates Duration mode bounds and readable wait turn messages", () => {
    expect(evaluateCustomDuration("2094-11-14 23:15", 0, 0, 0).valid).toBe(false);
    expect(evaluateCustomDuration("2094-11-14 23:15", 31, 0, 0).valid).toBe(false);
    const negativeDur = evaluateCustomDuration("2094-11-14 23:15", 0, -1, 30);
    expect(negativeDur.valid).toBe(false);
    expect(negativeDur.error).toBe("Values cannot be negative.");

    const okCanonical = evaluateCustomDuration("2094-11-14 23:15", 0, 1, 30);
    expect(okCanonical.valid).toBe(true);
    expect(okCanonical.totalMinutes).toBe(90);
    expect(okCanonical.previewLabel).toBe("+1h 30m → 2094-11-15 00:45");

    const okCustom = evaluateCustomDuration("Cycle 42", 0, 2, 0);
    expect(okCustom.valid).toBe(true);
    expect(okCustom.previewLabel).toBe("+2h");

    expect(
      formatWaitUserMessage({
        targetWorldTimestamp: "2094-11-15 08:00",
        currentWorldTimestamp: "2094-11-14 23:15",
      })
    ).toBe("[Advance the story: wait until 08:00 (8h 45m)]");

    expect(formatWaitUserMessage({ durationMinutes: 90 })).toBe(
      "[Advance the story: wait for 1h 30m]"
    );
  });

  it("renders PassTimeDrawer Custom selector on canonical and custom clocks with type=button safety", () => {
    const canonicalUntilHtml = ReactDOMServer.renderToStaticMarkup(
      <PassTimeDrawer
        worldTimestamp="2094-11-14 23:15"
        isBusy={false}
        handleInvokeNarrator={vi.fn()}
        onClose={vi.fn()}
        initialCustomOpen
        initialCustomMode="until"
      />
    );
    expect(canonicalUntilHtml).toContain("Until time");
    expect(canonicalUntilHtml).toContain("Duration");
    expect(canonicalUntilHtml).toContain("Tomorrow");
    expect(canonicalUntilHtml).toContain("→ 2094-11-15 00:00 (+45m)");
    expect(canonicalUntilHtml).toContain('type="date"');
    expect(canonicalUntilHtml).toContain('type="time"');
    expect(canonicalUntilHtml).not.toContain("<button type=\"submit\"");

    const customCalHtml = ReactDOMServer.renderToStaticMarkup(
      <PassTimeDrawer
        worldTimestamp="Cycle 42"
        isBusy={false}
        handleInvokeNarrator={vi.fn()}
        onClose={vi.fn()}
        initialCustomOpen
      />
    );
    expect(customCalHtml).toContain("Requires a YYYY-MM-DD HH:MM world clock");
    expect(customCalHtml).toContain('aria-label="Wait hours"');
    expect(customCalHtml).toContain("+1h");
  });

  it("infers narrator advance turns cleanly across legacy and readable wait messages", () => {
    expect(
      inferNarratorTurnOptions(makeAdvanceTurn("[Advance the story: wait for 1h 30m]", 90))
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: 90,
    });
    expect(
      inferNarratorTurnOptions(
        makeAdvanceTurn("[Advance the story: wait until 08:00 (8h 45m)]", 525)
      )
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: 525,
    });
    expect(
      inferNarratorTurnOptions(
        makeAdvanceTurn("[Advance the story: wait until 08:00 (8h 45m)]", 525),
        "[Advance the story: wait until 09:00]"
      )
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: undefined,
      narratorDirective: "wait until 09:00",
    });
    expect(
      inferNarratorTurnOptions(
        makeAdvanceTurn("[Advance the story: wait for 90 minutes]", 90),
        "[Advance the story: 45 minutes elapse while waiting for the contact]"
      )
    ).toMatchObject({
      isNarrator: true,
      narrativeMode: "advance",
      durationMinutes: undefined,
      narratorDirective: "45 minutes elapse while waiting for the contact",
    });
    expect(
      resolveReplayWaitDurationMinutes(
        makeAdvanceTurn("[Advance the story: wait until morning]", 525),
        undefined
      )
    ).toBe(525);
    expect(
      resolveReplayWaitDurationMinutes(
        makeAdvanceTurn("[Advance the story: wait for 45 minutes]", null),
        45
      )
    ).toBe(45);
  });
});
