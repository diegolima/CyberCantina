import React from "react";
import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProfileBehaviorCards, type ProfileBehaviorValues } from "../../components/auth/ProfileBehaviorCards";
import { ContextHealthModal } from "../../components/chat/ContextHealthModal";
import { ReasoningEffortControl } from "../../components/models/ReasoningEffortControl";
import {
  computePhaseReasoningTotals,
  computeTurnReasoningTotals,
  formatOutputTokensWithReasoning,
} from "../../components/chat/proseTelemetryHelpers";
import type {
  LlmCallTelemetry,
  ModelProfile,
  ProfileModelSettingsResponse,
  TurnTelemetry,
} from "../../types";
import {
  buildUserModelSettingsPayload,
  extractDraftFromProfileSettings,
  isActorProfileOverridden,
  isChapterProfileChanged,
} from "../profilePreferences";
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

    const chapterHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ReasoningEffortControl, {
        value: "low",
        onChange: () => {},
        roleHint: "chapter",
        maxTokens: 1024,
      })
    );
    expect(chapterHtml).toContain("Max tokens is 1024.");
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

    const modalHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ContextHealthModal, {
        isOpen: true,
        onClose: () => {},
        telemetry: turnFromTotal,
        turnDepth: 3,
        initialExpandedPhases: { phase3_cognition: true },
      })
    );
    expect(modalHtml).toContain("200 tok (45 thinking)");
    expect(modalHtml).toContain("30 thinking");
    expect(modalHtml).toContain("80 (30 thinking)");
  });

  it("round-trips reasoning_effort across profilePreferences and ProfileBehaviorCards SSR", () => {
    const baseProfile: ModelProfile = {
      provider_id: "prov_1",
      model: "gpt-5",
      temperature: 0.7,
      max_tokens: 2048,
      timeout_seconds: 120,
      keep_alive_minutes: 30,
      context_size: 16384,
      reasoning_effort: "auto",
    };
    const settingsResp: ProfileModelSettingsResponse = {
      allow_user_model_overrides: true,
      allow_user_providers: false,
      warnings: [],
      has_override: true,
      effective_actor_profile: { ...baseProfile, reasoning_effort: "low" },
      effective_clerk_profile: { ...baseProfile, reasoning_effort: "high" },
      effective_working_memory_turns: 12,
      effective_max_scene_flags: 10,
      effective_agent_dispatch_mode: "sequential",
      effective_persona_disclosure_mode: "llm_intent",
      effective_gm_model_role: "primary",
      effective_gm_temperature: 0.5,
      effective_gm_max_tokens: 1024,
      effective_gm_tools_enabled: false,
      effective_gm_reasoning_effort: "medium",
      effective_chapter_actor_profile: { ...baseProfile, reasoning_effort: "minimal" },
      effective_chapter_max_tokens: 4096,
      effective_chapter_context_size: null,
      effective_chapter_temperature: 0.7,
      effective_model_routing: { enabled: false, classifier_profile: null, fallback_rule_id: null, rules: [] },
      user_actor_profile: { ...baseProfile, reasoning_effort: "low" },
      user_clerk_profile: { ...baseProfile, reasoning_effort: "high" },
      user_gm_reasoning_effort: "medium",
      user_chapter_actor_profile: { ...baseProfile, reasoning_effort: "minimal" },
      default_actor_profile: { ...baseProfile, reasoning_effort: "auto" },
      default_clerk_profile: { ...baseProfile, reasoning_effort: "auto" },
      default_working_memory_turns: 12,
      default_max_scene_flags: 10,
      default_gm_model_role: "primary",
      default_gm_temperature: 0.5,
      default_gm_max_tokens: 1024,
      default_gm_tools_enabled: false,
      default_gm_reasoning_effort: "auto",
      default_chapter_actor_profile: null,
      default_chapter_max_tokens: 4096,
      default_chapter_context_size: null,
      default_chapter_temperature: 0.7,
      default_model_routing: { enabled: false, classifier_profile: null, fallback_rule_id: null, rules: [] },
    };

    const draft = extractDraftFromProfileSettings(settingsResp);
    expect(draft.actorReasoningEffort).toBe("low");
    expect(draft.clerkReasoningEffort).toBe("high");
    expect(draft.gmReasoningEffort).toBe("medium");
    expect(isActorProfileOverridden({ ...settingsResp, user_actor_profile: null }, draft)).toBe(true);
    expect(
      isActorProfileOverridden(
        { ...settingsResp, user_actor_profile: null },
        { ...draft, actorReasoningEffort: "auto" }
      )
    ).toBe(false);
    expect(
      isChapterProfileChanged(
        { ...baseProfile, reasoning_effort: "low" },
        { ...baseProfile, reasoning_effort: "auto" }
      )
    ).toBe(true);

    const payload = buildUserModelSettingsPayload(draft, settingsResp);
    expect(payload.actor_profile?.reasoning_effort).toBe("low");
    expect(payload.clerk_profile?.reasoning_effort).toBe("high");
    expect(payload.gm_reasoning_effort).toBe("medium");
    expect(payload.chapter_actor_profile?.reasoning_effort).toBe("minimal");

    const behaviorVals: ProfileBehaviorValues = {
      workingMemoryTurns: 12,
      minWorkingMemoryTurns: 4,
      lodSummaryChunks: 6,
      lodImportanceBonus: 2,
      zone2BudgetSharePct: 45,
      recallBudgetProseTokens: 450,
      recallBudgetCognitionTokens: 450,
      maxSceneFlags: 10,
      agentDispatchMode: "sequential",
      personaDisclosureMode: "llm_intent",
      gmModelRole: "primary",
      gmTemperature: 0.5,
      gmMaxTokens: 1024,
      gmToolsEnabled: false,
      gmReasoningEffort: "medium",
    };
    const behaviorHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(ProfileBehaviorCards, {
        values: behaviorVals,
        defaults: { ...behaviorVals, gmReasoningEffort: "auto" },
        isLocked: false,
        singleUserMode: true,
        gmSupportedEfforts: ["low", "high"],
        onChangeField: () => {},
      })
    );
    expect(behaviorHtml).toContain("GM Reasoning Effort");
    expect(behaviorHtml).toContain("clamps <strong>Medium</strong> to <strong>low</strong>");
    expect(behaviorHtml).toMatch(/disabled[^>]*title="Minimal is not listed/);
  });
});
