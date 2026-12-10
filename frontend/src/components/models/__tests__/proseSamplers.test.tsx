import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ProfileModelSettingsResponse } from "../../../types";
import {
  buildUserModelSettingsPayload,
  extractDraftFromProfileSettings,
  isActorProfileOverridden,
  isChapterProfileChanged,
  serializeProfileModelPayload,
} from "../../../utils/profilePreferences";
import {
  SAMPLER_PRESETS,
  canonicalizeSamplers,
  formatSamplersSummary,
  getSamplerCapabilities,
  getUnsupportedActiveSamplers,
  getUnwindowedBypassedSamplers,
} from "../../../utils/samplerPresets";
import { ChapterModelOverrideControl } from "../../auth/ChapterModelOverrideControl";
import { ProvidersProvider } from "../../providers/ProvidersContext";
import { ProseSamplerControl } from "../ProseSamplerControl";

function makeProfileSettings(): ProfileModelSettingsResponse {
  const actor = {
    provider_id: "prov-1",
    model: "qwen2.5:14b",
    temperature: 0.75,
    max_tokens: 1024,
    timeout_seconds: 120,
    keep_alive_minutes: 30,
    context_size: 12288,
    samplers: null,
  };
  const clerk = {
    provider_id: "prov-1",
    model: "qwen2.5:7b",
    temperature: 0.2,
    max_tokens: 768,
    timeout_seconds: 120,
    keep_alive_minutes: 30,
    context_size: 8192,
  };
  return {
    allow_user_model_overrides: true,
    allow_user_providers: false,
    provider_credential_store: "prefer_server",
    warnings: [],
    effective_clerk_mirrors_actor: false,
    user_clerk_mirrors_actor: null,
    default_clerk_mirrors_actor: false,
    has_override: false,
    effective_actor_profile: actor,
    effective_clerk_profile: clerk,
    effective_working_memory_turns: 12,
    effective_max_scene_flags: 10,
    effective_agent_dispatch_mode: "sequential",
    effective_persona_disclosure_mode: "llm_intent",
    effective_min_working_memory_turns: 4,
    effective_lod_summary_chunks: 6,
    effective_lod_importance_bonus: 2,
    effective_zone2_budget_share_pct: 45,
    effective_recall_budget_prose_tokens: 450,
    effective_recall_budget_cognition_tokens: 450,
    effective_gm_model_role: "primary",
    effective_gm_temperature: 0.5,
    effective_gm_max_tokens: 1024,
    effective_gm_tools_enabled: false,
    effective_chapter_actor_profile: null,
    effective_chapter_max_tokens: 4096,
    effective_chapter_context_size: null,
    effective_chapter_temperature: 0.7,
    effective_model_routing: {
      enabled: false,
      classifier_profile: null,
      fallback_rule_id: null,
      rules: [],
    },
    active_prompt_preset_id: null,
    default_actor_profile: actor,
    default_clerk_profile: clerk,
    default_working_memory_turns: 12,
    default_max_scene_flags: 10,
    default_agent_dispatch_mode: "sequential",
    default_persona_disclosure_mode: "llm_intent",
    default_min_working_memory_turns: 4,
    default_lod_summary_chunks: 6,
    default_lod_importance_bonus: 2,
    default_zone2_budget_share_pct: 45,
    default_recall_budget_prose_tokens: 450,
    default_recall_budget_cognition_tokens: 450,
    default_gm_model_role: "primary",
    default_gm_temperature: 0.5,
    default_gm_max_tokens: 1024,
    default_gm_tools_enabled: false,
    default_chapter_actor_profile: null,
    default_chapter_max_tokens: 4096,
    default_chapter_context_size: null,
    default_chapter_temperature: 0.7,
    default_model_routing: {
      enabled: false,
      classifier_profile: null,
      fallback_rule_id: null,
      rules: [],
    },
  };
}

describe("samplerPresets & profilePreferences canonicalization", () => {
  it("canonicalizes default and empty custom to null and stamps named presets", () => {
    expect(canonicalizeSamplers(null)).toBeNull();
    expect(canonicalizeSamplers({ preset: "default" })).toBeNull();
    expect(canonicalizeSamplers({ preset: "custom" })).toBeNull();
    expect(
      canonicalizeSamplers({ preset: "balanced", top_p: 0.1 })
    ).toEqual({
      preset: "balanced",
      ...SAMPLER_PRESETS.balanced,
    });
  });

  it("treats null and { preset: 'default' } identically in autosave signatures & override detection", () => {
    const settings = makeProfileSettings();
    const draftNull = extractDraftFromProfileSettings(settings);
    const payloadNull = buildUserModelSettingsPayload(draftNull, settings);
    const payloadDefault = buildUserModelSettingsPayload(
      { ...draftNull, actorSamplers: { preset: "default" } },
      settings
    );
    expect(serializeProfileModelPayload(payloadNull)).toBe(
      serializeProfileModelPayload(payloadDefault)
    );
    expect(
      isActorProfileOverridden(settings, {
        ...draftNull,
        actorSamplers: { preset: "default" },
      })
    ).toBe(false);
    expect(
      isActorProfileOverridden(settings, {
        ...draftNull,
        actorSamplers: { preset: "balanced" },
      })
    ).toBe(true);
  });

  it("detects chapter sampler changes in serialization and isChapterProfileChanged", () => {
    const settings = makeProfileSettings();
    const draftA = extractDraftFromProfileSettings(settings);
    draftA.chapterActorProfile = {
      provider_id: "prov-1",
      model: "qwen2.5:14b",
      temperature: 0.7,
      max_tokens: 4096,
      timeout_seconds: 120,
      samplers: null,
    };
    const draftB = {
      ...draftA,
      chapterActorProfile: {
        ...draftA.chapterActorProfile,
        samplers: { preset: "anti_cliche" as const },
      },
    };
    expect(
      serializeProfileModelPayload(buildUserModelSettingsPayload(draftA, settings))
    ).not.toBe(
      serializeProfileModelPayload(buildUserModelSettingsPayload(draftB, settings))
    );
    expect(
      isChapterProfileChanged(draftA.chapterActorProfile, draftB.chapterActorProfile)
    ).toBe(true);
  });

  it("detects model_routing rule sampler changes and deep-clones rule samplers on draft extraction", () => {
    const settings = makeProfileSettings();
    const routing = {
      enabled: true,
      classifier_profile: null,
      fallback_rule_id: null,
      rules: [
        {
          id: "r1",
          name: "Action",
          condition: "Combat scenes",
          scope: "actor_only" as const,
          fast_trigger_keywords: ["sword"],
          fast_trigger_narrative_modes: [],
          confidence_threshold: 0.7,
          enabled: true,
          cooldown_turns: 0,
          prompt_addendum: "",
          strict_no_primary_fallback: false,
          actor_profile: {
            provider_id: "prov-1",
            model: "qwen2.5:14b",
            temperature: 0.75,
            max_tokens: 1024,
            timeout_seconds: 120,
            samplers: { preset: "balanced" as const, ...SAMPLER_PRESETS.balanced },
          },
          clerk_profile: null,
        },
      ],
    };
    settings.default_model_routing = routing;
    settings.effective_model_routing = routing;
    const draftA = extractDraftFromProfileSettings(settings);
    const draftB = extractDraftFromProfileSettings(settings);
    draftB.modelRouting.rules[0].actor_profile.samplers = {
      preset: "custom",
      dry_multiplier: 0.9,
    };
    expect(routing.rules[0].actor_profile.samplers?.preset).toBe("balanced");
    expect(
      serializeProfileModelPayload(buildUserModelSettingsPayload(draftA, settings))
    ).not.toBe(
      serializeProfileModelPayload(buildUserModelSettingsPayload(draftB, settings))
    );
  });

  it("reports provider capability notices accurately", () => {
    const ollamaCaps = getSamplerCapabilities({
      providerType: "ollama",
      model: "qwen2.5:14b",
    });
    const skipped = getUnsupportedActiveSamplers(
      { preset: "anti_cliche" },
      ollamaCaps
    );
    expect(skipped.map((s) => s.key)).toEqual([
      "dry_multiplier",
      "dry_base",
      "dry_allowed_length",
      "xtc_probability",
      "xtc_threshold",
    ]);

    const claudeCaps = getSamplerCapabilities({
      providerType: "openrouter",
      model: "anthropic/claude-3.7-sonnet",
    });
    expect(claudeCaps.claudeTopPBlocked).toBe(true);
    expect(
      getUnsupportedActiveSamplers({ preset: "grounded" }, claudeCaps).map(
        (s) => s.key
      )
    ).toEqual(["top_p", "repeat_last_n"]);
  });
});

describe("ProseSamplerControl SSR", () => {
  it("renders upfront 5-option preset bar, collapsed Advanced Samplers, and Ollama capability notice", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "balanced", ...SAMPLER_PRESETS.balanced }}
          onChange={vi.fn()}
          providerType="ollama"
          model="qwen2.5:14b"
        />
      </ProvidersProvider>
    );
    expect(html).toContain("Anti-Repetition Preset");
    expect(html).toContain("Default");
    expect(html).toContain("Balanced");
    expect(html).toContain("Anti-Cliché");
    expect(html).toContain("Grounded");
    expect(html).toContain("Custom");
    expect(html).toContain("Advanced Samplers");
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("Skipped on Ollama:");
    expect(html).toContain(
      formatSamplersSummary({ preset: "balanced", ...SAMPLER_PRESETS.balanced })
    );
    expect(html).toContain("Unsupported");

    const claudeHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "grounded", ...SAMPLER_PRESETS.grounded }}
          onChange={vi.fn()}
          providerType="openrouter"
          model="anthropic/claude-3.7-sonnet"
        />
      </ProvidersProvider>
    );
    expect(claudeHtml).toContain("Claude omits Top-P when Temperature is set");

    const inheritHintHtml = ReactDOMServer.renderToStaticMarkup(
      <ChapterModelOverrideControl
        idPrefix="test-chap"
        value={null}
        fallbackProfile={{
          provider_id: "prov-1",
          model: "qwen2.5:14b",
          temperature: 0.75,
          max_tokens: 1024,
          timeout_seconds: 120,
          samplers: { preset: "anti_cliche" },
        }}
        onChange={vi.fn()}
      />
    );
    expect(inheritHintHtml).toContain("inherit your Primary Actor preset (Anti-Cliché)");
  });

  it("surfaces unwindowed bypass notices and editable Bypassed pills for cloud presets and long-form Custom", () => {
    const orBalancedBypass = getUnwindowedBypassedSamplers(
      { preset: "balanced" },
      { providerType: "openrouter", model: "moonshotai/kimi-k3", maxTokens: 1024, roleHint: "actor" }
    );
    expect(orBalancedBypass.reason).toBe("unwindowed_preset");
    expect(orBalancedBypass.specs.map((s) => s.key)).toEqual([
      "frequency_penalty",
      "repeat_penalty",
    ]);

    const orCustomShort = getUnwindowedBypassedSamplers(
      { preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 },
      { providerType: "openrouter", model: "moonshotai/kimi-k3", maxTokens: 1024, roleHint: "actor" }
    );
    expect(orCustomShort.reason).toBeNull();
    expect(orCustomShort.specs).toEqual([]);

    const orCustomChapter = getUnwindowedBypassedSamplers(
      { preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 },
      { providerType: "openrouter", model: "moonshotai/kimi-k3", maxTokens: 512, roleHint: "chapter" }
    );
    expect(orCustomChapter.reason).toBe("unwindowed_long_form");
    expect(orCustomChapter.specs.map((s) => s.key)).toEqual([
      "frequency_penalty",
      "repeat_penalty",
    ]);

    const ollamaLong = getUnwindowedBypassedSamplers(
      { preset: "balanced" },
      { providerType: "ollama", model: "qwen2.5:14b", maxTokens: 4096, roleHint: "chapter" }
    );
    expect(ollamaLong.reason).toBeNull();

    const orBalancedHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "balanced", ...SAMPLER_PRESETS.balanced }}
          onChange={vi.fn()}
          providerType="openrouter"
          model="moonshotai/kimi-k3"
          maxTokens={1024}
          roleHint="actor"
        />
      </ProvidersProvider>
    );
    expect(orBalancedHtml).toContain("Auto-bypassed on OpenRouter (no sliding window): Freq, Rep");
    expect(orBalancedHtml).toContain("Bypassed");

    const orCustomChapterHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 }}
          onChange={vi.fn()}
          providerType="openrouter"
          model="moonshotai/kimi-k3"
          maxTokens={4096}
          roleHint="chapter"
        />
      </ProvidersProvider>
    );
    expect(orCustomChapterHtml).toContain("Auto-bypassed for long-form output (&gt; 1,024 tokens, no sliding window)");
    expect(orCustomChapterHtml).toContain("Bypassed");
    // Custom sliders remain editable and clearable when bypassed (no disabled attribute on Freq Pen input).
    expect(orCustomChapterHtml).toContain('aria-label="Reset Frequency Penalty to Auto"');
    expect(orCustomChapterHtml).not.toMatch(/aria-label="Frequency Penalty"[^>]*disabled/);

    // Claude short-turn Custom keeps supported penalties without nested parentheses in the notice.
    const claudeShortHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "custom", top_p: 0.9, frequency_penalty: 0.15 }}
          onChange={vi.fn()}
          providerType="openrouter"
          model="anthropic/claude-3.7-sonnet"
          maxTokens={1024}
          roleHint="actor"
        />
      </ProvidersProvider>
    );
    expect(claudeShortHtml).toContain("Claude omits Top-P when Temperature is set (Top-P skipped; supported penalties still apply).");
    expect(claudeShortHtml).not.toContain("Bypassed");

    // Actor maxTokens boundary: 1024 keeps Custom unwindowed penalties, 1025 bypasses them.
    const actorAtLimit = getUnwindowedBypassedSamplers(
      { preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 },
      { providerType: "openrouter", model: "moonshotai/kimi-k3", maxTokens: 1024, roleHint: "actor" }
    );
    expect(actorAtLimit.specs).toEqual([]);
    const actorOverLimit = getUnwindowedBypassedSamplers(
      { preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 },
      { providerType: "openrouter", model: "moonshotai/kimi-k3", maxTokens: 1025, roleHint: "actor" }
    );
    expect(actorOverLimit.specs.map((s) => s.key)).toEqual(["frequency_penalty", "repeat_penalty"]);

    // Chapter role at maxTokens=512 uses Chapter Novelization phrasing rather than > 1,024 tokens.
    const orCustomChapterShortHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ProseSamplerControl
          value={{ preset: "custom", frequency_penalty: 0.15, repeat_penalty: 1.05 }}
          onChange={vi.fn()}
          providerType="openrouter"
          model="moonshotai/kimi-k3"
          maxTokens={512}
          roleHint="chapter"
        />
      </ProvidersProvider>
    );
    expect(orCustomChapterShortHtml).toContain("Auto-bypassed for Chapter Novelization (no sliding window): Freq, Rep");
    expect(orCustomChapterShortHtml).not.toContain("&gt; 1,024 tokens");
  });
});
