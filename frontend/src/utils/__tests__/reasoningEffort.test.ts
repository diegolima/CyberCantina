import React from "react";
import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ReasoningEffortControl } from "../../components/models/ReasoningEffortControl";
import {
  computePhaseReasoningTotals,
  computeTurnReasoningTotals,
  formatOutputTokensWithReasoning,
} from "../../components/chat/proseTelemetryHelpers";
import type { LlmCallTelemetry, TurnTelemetry } from "../../types";
import {
  clampEffortToSupported,
  getReasoningEffortLabel,
  getReasoningTierSupport,
  normalizeReasoningEffort,
  shouldShowLowMaxTokensReasoningHint,
} from "../reasoningEffort";

describe("reasoningEffort utilities", () => {
  it("normalizes unknown/whitespace values to auto and preserves valid tiers", () => {
    expect(normalizeReasoningEffort(undefined)).toBe("auto");
    expect(normalizeReasoningEffort("unknown")).toBe("auto");
    expect(normalizeReasoningEffort("  MEDIUM ")).toBe("medium");
    expect(normalizeReasoningEffort("off")).toBe("off");
    expect(getReasoningEffortLabel("minimal")).toBe("Minimal");
  });

  it("clamps explicit efforts to nearest supported tier breaking ties lower", () => {
    expect(clampEffortToSupported("medium", ["low", "high"])).toBe("low");
    expect(clampEffortToSupported("minimal", ["low", "medium", "high"])).toBe("low");
    expect(clampEffortToSupported("high", ["medium"])).toBe("medium");
    expect(clampEffortToSupported("low", null)).toBe("low");
  });

  it("evaluates tier support metadata accurately", () => {
    expect(getReasoningTierSupport("auto", ["high"])).toEqual({
      supported: true,
      mappedTo: null,
    });
    expect(getReasoningTierSupport("off", ["high"])).toEqual({
      supported: true,
      mappedTo: null,
    });
    expect(getReasoningTierSupport("medium", ["low", "high"])).toEqual({
      supported: false,
      mappedTo: "low",
    });
    expect(getReasoningTierSupport("high", ["low", "high"])).toEqual({
      supported: true,
      mappedTo: null,
    });
  });

  it("flags low max_tokens hint only for active explicit effort under 1536", () => {
    expect(shouldShowLowMaxTokensReasoningHint("auto", 512)).toBe(false);
    expect(shouldShowLowMaxTokensReasoningHint("off", 512)).toBe(false);
    expect(shouldShowLowMaxTokensReasoningHint("medium", 1024)).toBe(true);
    expect(shouldShowLowMaxTokensReasoningHint("high", 1536)).toBe(false);
  });
});

describe("ReasoningEffortControl static markup", () => {
  it("disables unsupported explicit tiers and renders low max_tokens hint when active", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ReasoningEffortControl, {
        value: "medium",
        onChange: () => {},
        supportedEfforts: ["low", "high"],
        roleHint: "actor",
        maxTokens: 1024,
      })
    );
    expect(html).toContain('role="radiogroup"');
    expect(html).toContain("clamps <strong>Medium</strong> to <strong>low</strong>");
    expect(html).toContain("Max tokens is 1024.");
    // Minimal is unsupported and inactive so its radio button is disabled
    expect(html).toMatch(/disabled[^>]*title="Minimal is not listed/);
  });

  it("omits low max_tokens hint for Clerk role or Auto effort", () => {
    const clerkHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ReasoningEffortControl, {
        value: "high",
        onChange: () => {},
        roleHint: "clerk",
        maxTokens: 512,
      })
    );
    expect(clerkHtml).not.toContain("Max tokens is");

    const autoHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ReasoningEffortControl, {
        value: "auto",
        onChange: () => {},
        roleHint: "actor",
        maxTokens: 512,
      })
    );
    expect(autoHtml).not.toContain("Max tokens is");
  });
});

describe("proseTelemetryHelpers reasoning formatting", () => {
  it("sums phase and turn reasoning tokens and formats parenthetical counts", () => {
    const c1: LlmCallTelemetry = {
      phase: "phase3_cognition",
      label: "Cog",
      provider_type: "openrouter",
      model: "gpt-5",
      prompt_tokens: 100,
      completion_tokens: 80,
      reasoning_tokens: 30,
      finish_reason: "stop",
      retries: 0,
      duration_ms: 120,
      usage_source: "exact",
    };
    const c2: LlmCallTelemetry = {
      phase: "phase4_prose",
      label: "Prose",
      provider_type: "openrouter",
      model: "gpt-5",
      prompt_tokens: 200,
      completion_tokens: 120,
      reasoning_tokens: 0,
      finish_reason: "stop",
      retries: 0,
      duration_ms: 220,
      usage_source: "exact",
    };
    expect(computePhaseReasoningTotals([c1, c2])).toBe(30);

    const turnFromTotal: TurnTelemetry = {
      overall_status: "healthy",
      total_prompt_tokens: 300,
      total_completion_tokens: 200,
      total_reasoning_tokens: 45,
      usage_source: "exact",
      phase5_pending: false,
      phases: {
        phase3_cognition: {
          phase: "phase3_cognition",
          status: "healthy",
          call_count: 1,
          peak_prompt_tokens: 100,
          total_prompt_tokens: 100,
          total_completion_tokens: 80,
          usage_source: "exact",
          truncated_output: false,
          calls: [c1],
        },
        phase4_prose: {
          phase: "phase4_prose",
          status: "healthy",
          call_count: 1,
          peak_prompt_tokens: 200,
          total_prompt_tokens: 200,
          total_completion_tokens: 120,
          usage_source: "exact",
          truncated_output: false,
          calls: [c2],
        },
      },
    };
    expect(computeTurnReasoningTotals(turnFromTotal)).toBe(45);

    const turnFallback: TurnTelemetry = {
      ...turnFromTotal,
      total_reasoning_tokens: undefined,
    };
    expect(computeTurnReasoningTotals(turnFallback)).toBe(30);

    expect(formatOutputTokensWithReasoning(200, 45, " tok")).toBe("200 tok (45 thinking)");
    expect(formatOutputTokensWithReasoning(200, 0, " tok")).toBe("200 tok");
    expect(formatOutputTokensWithReasoning(200, null)).toBe("200");
  });
});
