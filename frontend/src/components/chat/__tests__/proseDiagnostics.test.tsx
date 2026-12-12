import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { AppendNarratorHintStatus } from "../../../utils/mentions";
import type {
  CampaignStateBundle,
  CharacterRecord,
  LocationNode,
  ProseDiagnosticsResponse,
  TurnNodeRecord,
} from "../../../types";
import { ContextHealthModal } from "../ContextHealthModal";
import { ContextHealthProseTab } from "../ContextHealthProseTab";
import { LiveStreamingTurnCard } from "../LiveStreamingTurnCard";
import { ProseGuidancePill } from "../ProseGuidancePill";
import { ProseVarietyPill } from "../ProseVarietyPill";
import { ProseAutoModeBar } from "../proseDiagnostics/ProseAutoModeBar";
import { ProseGuidanceImpactPanel } from "../proseDiagnostics/ProseGuidanceImpactPanel";
import {
  applyTopNarratorHints,
  formatTurnDepthSummary,
  resolveActorSamplerCta,
} from "../proseDiagnosticsHelpers";
import { PROSE_GUIDANCE_MAX_CHARS } from "../../../utils/mentions";

function makeBundle(): CampaignStateBundle {
  const loc: LocationNode = {
    id: "loc_1",
    world_id: "w_1",
    name: "Cantina",
    summary: "Neon bar",
    description: "Humid air.",
    environmental_tags: [],
    is_starting_location: true,
  };
  const char: CharacterRecord = {
    id: "c_1",
    version: 1,
    world_id: "w_1",
    name: "Kira",
    tagline: "Fixer",
    physical_appearance: "Jacket",
    core_persona: "Sharp",
    communication_style: ["dry"],
    quirks_flaws: [],
    moral_code: ["Pragmatic"],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0.1,
      arousal: 0.3,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Watch",
      default_plan: "Wait",
    },
    voice_anchors: [],
    equipped: [],
    inventory: [],
    memory_shards: [],
    initial_message: "Sit.",
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    pending_deletion: false,
    created_at: "2026-01-01T00:00:00Z",
  };
  const turn: TurnNodeRecord = {
    id: "t_1",
    campaign_id: "camp_1",
    depth_index: 1,
    user_message: "Look around.",
    actor_id: "c_1",
    raw_prose: "Dust drifted.",
    cognition: {
      recall: "",
      feeling: "",
      valence: 0,
      arousal: 0,
      want: "",
      plan: "",
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "calm",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 12,
        relevant_modifier: 0,
      },
    },
    world_snapshot: {
      turn_id: "t_1",
      world_timestamp: "2026-01-01 12:00",
      active_location_id: "loc_1",
      scene_flags: [],
    },
    character_state: {
      turn_id: "t_1",
      character_id: "c_1",
      current_location_id: "loc_1",
      mood_label: "Calm",
      valence: 0,
      arousal: 0,
      active_want: "Watch",
      active_plan: "Wait",
      relationship_notes: {},
      inventory: [],
    },
    recalled_items: [],
    created_at: "2026-01-01T00:00:00Z",
  };
  return {
    campaign: {
      id: "camp_1",
      name: "Diag Campaign",
      world_id: "w_1",
      character_id: "c_1",
      active_leaf_turn_id: "t_1",
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [turn],
    all_turn_nodes: [turn],
    current_world_snapshot: turn.world_snapshot,
    current_character_state: turn.character_state!,
    character_records: { c_1: char },
    active_location: loc,
    neighbor_locations: [],
    visible_locations: [loc],
    episodic_chunks: [],
  };
}

const SAMPLE_ELEVATED_REPORT: ProseDiagnosticsResponse = {
  campaign_id: "camp_1",
  leaf_turn_id: "t_1",
  window_requested: 20,
  analyzed_turn_count: 6,
  total_words: 420,
  total_sentences: 32,
  lexical_diversity_mattr: 0.58,
  overall_status: "elevated",
  repeated_phrases: [
    {
      phrase: "static hummed",
      ngram_size: 2,
      count: 4,
      turn_count: 3,
      turn_depths: [2, 4, 6],
      sample_snippet: "Static hummed above the concourse relay.",
      severity: "medium",
      hint_text: "Vary imagery instead of reusing 'static hummed'.",
    },
  ],
  mannerism_hits: [
    {
      family_id: "breath_exhale",
      family_label: "Breath & Sigh Tics",
      matched_variants: ["let out a breath"],
      count: 5,
      turn_count: 4,
      turn_depths: [1, 2, 4, 6],
      speaker_names: ["Kira"],
      severity: "high",
      hint_text: "Vary physical beats instead of repeating breath or sigh cues.",
    },
  ],
  sentence_openers: [
    {
      opener: "she felt",
      count: 6,
      turn_count: 4,
      share_pct: 18.8,
      turn_depths: [1, 3, 5, 6],
      severity: "high",
      hint_text: "Vary sentence openings instead of starting lines with 'she felt'.",
    },
  ],
  corrective_hints: [
    {
      id: "mannerism:breath_exhale",
      category: "mannerism",
      label: "Breath & Sigh Tics (5x)",
      hint_text: "Vary physical beats instead of repeating breath or sigh cues.",
      severity: "high",
      target_term: "Breath & Sigh Tics",
    },
    {
      id: "opener:she_felt",
      category: "opener",
      label: "Opener 'she felt' (18.8%)",
      hint_text: "Vary sentence openings instead of starting lines with 'she felt'.",
      severity: "high",
      target_term: "she felt",
    },
  ],
};

describe("applyTopNarratorHints & ContextHealthProseTab SSR", () => {
  it("applies top hints sequentially with partial-fit enforcement and duplicate counts", () => {
    const nearCap = `@narrator: ${"a".repeat(PROSE_GUIDANCE_MAX_CHARS - 35)}`;
    const res = applyTopNarratorHints(nearCap, [
      "Keep imagery concrete.",
      "This second hint is definitely longer than fifteen characters and overflows.",
    ]);
    expect(res.addedCount).toBe(1);
    expect(res.limitReached).toBe(true);
    expect(res.nextText).toContain("@narrator: Keep imagery concrete.");
    expect(res.nextText).not.toContain("second hint");

    const dupRes = applyTopNarratorHints(
      "@narrator: Keep imagery concrete.",
      ["Keep imagery concrete.", "Ground gestures in physical action."],
      3
    );
    expect(dupRes.duplicateCount).toBe(1);
    expect(dupRes.addedCount).toBe(1);
    expect(dupRes.limitReached).toBe(false);

    expect(formatTurnDepthSummary([1, 2, 3, 4, 5, 6, 7, 8])).toBe(
      "Turns …#3, #4, #5, #6, #7, #8"
    );
  });

  it("renders elevated report, added toggle state, clean state, insufficient_data, and error state", () => {
    const elevatedHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        leafTurnId="t_1"
        composerInputText="@narrator: Vary physical beats instead of repeating breath or sigh cues."
        onInsertNarratorHint={vi.fn<() => AppendNarratorHintStatus>(() => "added")}
        onApplyTopNarratorHints={vi.fn(() => ({
          addedCount: 1,
          duplicateCount: 1,
          limitReached: false,
        }))}
        onOpenSettings={vi.fn()}
        onFocusComposer={vi.fn()}
        initialDiagnostics={SAMPLE_ELEVATED_REPORT}
      />
    );
    expect(elevatedHtml).toContain("Elevated Repetition");
    expect(elevatedHtml).toContain("Breath &amp; Sigh Tics");
    expect(elevatedHtml).toContain("static hummed");
    expect(elevatedHtml).toContain("she felt...");
    expect(elevatedHtml).toContain("Added");
    expect(elevatedHtml).toContain("Actor Samplers");
    expect(elevatedHtml).toContain("Return to Composer");
    expect(elevatedHtml).toContain("58%");

    const cleanHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        initialDiagnostics={{
          ...SAMPLE_ELEVATED_REPORT,
          overall_status: "clean",
          repeated_phrases: [],
          mannerism_hits: [],
          sentence_openers: [],
          corrective_hints: [],
        }}
      />
    );
    expect(cleanHtml).toContain("No notable repetition detected");

    const insufHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        initialDiagnostics={{
          ...SAMPLE_ELEVATED_REPORT,
          analyzed_turn_count: 1,
          overall_status: "insufficient_data",
          repeated_phrases: [],
          mannerism_hits: [],
          sentence_openers: [],
          corrective_hints: [],
        }}
      />
    );
    expect(insufHtml).toContain("Need at least 3 generated turns on this branch");

    const errHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        initialDiagnosticsError="Diagnostics unavailable."
      />
    );
    expect(errHtml).toContain("Diagnostics unavailable.");
    expect(errHtml).toContain("Retry");
  });

  it("gates Prose Variety tab on bundle presence in ContextHealthModal", () => {
    const withBundle = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={vi.fn()}
        telemetry={null}
        bundle={makeBundle()}
        initialTab="prose_variety"
        initialDiagnostics={SAMPLE_ELEVATED_REPORT}
      />
    );
    expect(withBundle).toContain("Prose Variety");
    expect(withBundle).toContain("Elevated Repetition");

    const withoutBundle = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthModal
        isOpen={true}
        onClose={vi.fn()}
        telemetry={null}
        bundle={null}
        initialTab="prose_variety"
      />
    );
    expect(withoutBundle).not.toContain('id="context-health-tab-prose-variety"');
    expect(withoutBundle).toContain("No turn telemetry recorded yet.");
  });

  it("renders ProseVarietyPill conditional states, Auto Mode bar, sparkline, impact ledger, and ProseGuidancePill outcomes", () => {
    expect(
      ReactDOMServer.renderToStaticMarkup(
        <ProseVarietyPill
          summary={{
            overall_status: "clean",
            finding_count: 0,
            analyzed_turn_count: 5,
            lexical_diversity_mattr: 0.72,
            auto_mode_enabled: false,
            auto_sensitivity: "balanced",
            active_auto_hints: [],
            cooldown_hint_ids: [],
            snoozed_hint_ids: [],
          }}
          onClick={vi.fn()}
        />
      )
    ).toBe("");

    const alertPill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "elevated",
          finding_count: 3,
          analyzed_turn_count: 8,
          lexical_diversity_mattr: 0.54,
          auto_mode_enabled: false,
          auto_sensitivity: "balanced",
          active_auto_hints: [],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(alertPill).toContain("3 tics");

    const autoActivePill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "mild",
          finding_count: 2,
          analyzed_turn_count: 8,
          lexical_diversity_mattr: 0.61,
          auto_mode_enabled: true,
          auto_sensitivity: "strict",
          active_auto_hints: [
            {
              hint_id: "mannerism:breath_exhale",
              category: "mannerism",
              label: "Breath & Sigh Tics (4x)",
              target_term: "Breath & Sigh Tics",
              hint_text: "Vary physical beats.",
              severity: "high",
              trigger_reason: "3 of last 5 turns",
              guided_streak: 1,
            },
          ],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(autoActivePill).toContain("Auto · 1");

    const quietAutoPill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "clean",
          finding_count: 0,
          analyzed_turn_count: 8,
          lexical_diversity_mattr: 0.75,
          auto_mode_enabled: true,
          auto_sensitivity: "gentle",
          active_auto_hints: [],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(quietAutoPill).toBe("");

    const mildAutoZeroHintsPill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "mild",
          finding_count: 2,
          analyzed_turn_count: 8,
          lexical_diversity_mattr: 0.65,
          auto_mode_enabled: true,
          auto_sensitivity: "gentle",
          active_auto_hints: [],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(mildAutoZeroHintsPill).toContain("2 tics");
    expect(mildAutoZeroHintsPill).not.toContain(">Auto<");

    const cleanAutoOffStaleHintsPill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "clean",
          finding_count: 0,
          analyzed_turn_count: 8,
          lexical_diversity_mattr: 0.75,
          auto_mode_enabled: false,
          auto_sensitivity: "gentle",
          active_auto_hints: [
            {
              hint_id: "mannerism:breath_exhale",
              category: "mannerism",
              label: "Breath & Sigh Tics",
              target_term: "Breath & Sigh Tics",
              hint_text: "Vary physical beats.",
              severity: "low",
              trigger_reason: "stale",
              guided_streak: 0,
            },
          ],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(cleanAutoOffStaleHintsPill).toBe("");

    const richReportHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        onOpenSettings={vi.fn()}
        proseVarietyAuto={{
          autoModeEnabled: true,
          autoSensitivity: "balanced",
          activeAutoHintIds: new Set(["mannerism:breath_exhale"]),
          actorSamplerContext: {
            providerType: "openai_compat",
            model: "llama-3.3-70b",
          },
          onToggleAutoMode: vi.fn(),
          onChangeSensitivity: vi.fn(),
          onUnmuteSnooze: vi.fn(),
        }}
        initialDiagnostics={{
          ...SAMPLE_ELEVATED_REPORT,
          window_turn_depths: [1, 2, 3, 4],
          auto_mode_enabled: true,
          auto_sensitivity: "balanced",
          active_auto_hints: [
            {
              hint_id: "mannerism:breath_exhale",
              category: "mannerism",
              label: "Breath & Sigh Tics (4x)",
              target_term: "Breath & Sigh Tics",
              hint_text: "Vary physical beats instead of repeating breath or sigh cues.",
              severity: "high",
              trigger_reason: "3 of last 5 turns",
              guided_streak: 1,
            },
          ],
          snoozed_hints: [
            {
              hint_id: "opener:she_felt",
              label: "Opener 'she felt'",
              snoozed_at_depth: 3,
              snooze_turns: 10,
            },
          ],
          turn_trend: [
            {
              turn_id: "t1",
              depth_index: 1,
              hit_count: 2,
              rolling_mattr: 0.55,
              has_manual_guidance: false,
              has_auto_guidance: false,
              applied_hint_ids: [],
              avoided_hint_ids: [],
            },
            {
              turn_id: "t2",
              depth_index: 2,
              hit_count: 1,
              rolling_mattr: 0.62,
              has_manual_guidance: false,
              has_auto_guidance: true,
              applied_hint_ids: ["mannerism:breath_exhale"],
              avoided_hint_ids: ["mannerism:breath_exhale"],
            },
          ],
          guidance_impacts: [
            {
              hint_id: "mannerism:breath_exhale",
              category: "mannerism",
              label: "Breath & Sigh Tics",
              target_term: "Breath & Sigh Tics",
              source: "auto",
              status: "active",
              verdict: "effective",
              before_hits: 3,
              before_turns: 4,
              after_hits: 0,
              after_turns: 2,
              guided_turn_depths: [2],
              hit_while_guided_depths: [],
              cooldown_remaining_turns: 0,
            },
            {
              hint_id: "phrase:static_hummed",
              category: "phrase",
              label: "'static hummed'",
              target_term: "static hummed",
              source: "manual",
              status: "cooldown",
              verdict: "low_effect",
              before_hits: 2,
              before_turns: 3,
              after_hits: 3,
              after_turns: 3,
              guided_turn_depths: [2, 3, 4],
              hit_while_guided_depths: [2, 3, 4],
              cooldown_remaining_turns: 4,
            },
          ],
        }}
      />
    );
    expect(richReportHtml).toContain("Auto Mode: On");
    expect(richReportHtml).toContain("Snoozed (1)");
    expect(richReportHtml).toContain("Branch Repetition &amp; MATTR Trend");
    expect(richReportHtml).toContain("Guidance Effectiveness (2)");
    expect(richReportHtml).toContain("3/4 before → 0/2 after");
    expect(richReportHtml).toContain("Effective");
    expect(richReportHtml).toContain("Try Actor Samplers (DRY/XTC)");
    expect(richReportHtml).toContain("Auto-active");
    expect(richReportHtml).toContain("prose-presence-strip");

    // TurnCard ProseGuidancePill & LiveStreamingTurnCard attribution labels & outcomes
    const autoPillHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidancePill
        guidance="Vary physical beats."
        defaultExpanded={true}
        appliedHints={[
          {
            hint_id: "mannerism:breath_exhale",
            category: "mannerism",
            target_term: "Breath & Sigh Tics",
            label: "Breath & Sigh Tics",
            hint_text: "Vary physical beats.",
            source: "auto",
            avoided_on_turn: true,
          },
        ]}
      />
    );
    expect(autoPillHtml).toContain("Auto prose guidance");
    expect(autoPillHtml).toContain("✓ avoided");

    const mixedPillHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidancePill
        guidance={"Vary physical beats.\nKeep pacing brisk."}
        defaultExpanded={true}
        appliedHints={[
          {
            hint_id: "mannerism:breath_exhale",
            category: "mannerism",
            target_term: "Breath & Sigh Tics",
            label: "Breath & Sigh Tics",
            hint_text: "Vary physical beats.",
            source: "auto",
            avoided_on_turn: false,
          },
        ]}
      />
    );
    expect(mixedPillHtml).toContain("@narrator + Auto");
    expect(mixedPillHtml).toContain("↻ still appeared");
    expect(mixedPillHtml).toContain("Keep pacing brisk.");

    const lowMattrOnlyPill = ReactDOMServer.renderToStaticMarkup(
      <ProseVarietyPill
        summary={{
          overall_status: "mild",
          finding_count: 0,
          analyzed_turn_count: 5,
          lexical_diversity_mattr: 0.49,
          auto_mode_enabled: false,
          auto_sensitivity: "balanced",
          active_auto_hints: [],
          cooldown_hint_ids: [],
          snoozed_hint_ids: [],
        }}
        onClick={vi.fn()}
      />
    );
    expect(lowMattrOnlyPill).toContain("Low variety");
    expect(lowMattrOnlyPill).not.toContain("0 tics");

    expect(
      ReactDOMServer.renderToStaticMarkup(
        <ProseVarietyPill
          summary={{
            overall_status: "insufficient_data",
            finding_count: 0,
            analyzed_turn_count: 2,
            lexical_diversity_mattr: 0.7,
            auto_mode_enabled: false,
            auto_sensitivity: "balanced",
            active_auto_hints: [],
            cooldown_hint_ids: [],
            snoozed_hint_ids: [],
          }}
          onClick={vi.fn()}
        />
      )
    ).toBe("");

    // Turning Auto Mode Off via proseVarietyAuto clears stale Auto-active badges even if initialDiagnostics still held active_auto_hints
    const toggledOffHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        proseVarietyAuto={{
          autoModeEnabled: false,
          autoSensitivity: "balanced",
          activeAutoHintIds: new Set(),
        }}
        initialDiagnostics={{
          ...SAMPLE_ELEVATED_REPORT,
          auto_mode_enabled: true,
          active_auto_hints: [
            {
              hint_id: "phrase:amber_neon",
              category: "phrase",
              label: "'amber neon' (4x)",
              target_term: "amber neon",
              hint_text: "Vary imagery instead of reusing 'amber neon'.",
              severity: "high",
              trigger_reason: "3 of last 5 turns",
              guided_streak: 1,
            },
          ],
        }}
      />
    );
    expect(toggledOffHtml).not.toContain("Auto-active");

    const bundle = makeBundle();
    const liveHtml = ReactDOMServer.renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          userMessage: "I check the latch.",
          proseGuidance: "Vary physical beats.",
          appliedProseHints: [
            {
              hint_id: "mannerism:breath_exhale",
              category: "mannerism",
              target_term: "Breath & Sigh Tics",
              label: "Breath & Sigh Tics",
              hint_text: "Vary physical beats.",
              source: "auto",
              avoided_on_turn: null,
            },
          ],
          preTurn: null,
          recalledItems: [],
          cognitionRaw: "",
          cognitionParsed: null,
          proseText: "",
          phaseStatus: "Streaming...",
        }}
        bundle={bundle}
        character={bundle.character_records!.c_1}
        allCampaignCharacters={[bundle.character_records!.c_1]}
        presentCharacterIds={["c_1"]}
        phase3Progress={null}
      />
    );
    expect(liveHtml).toContain("Auto prose guidance");
  });

  it("renders capability-aware Impact Panel CTAs, elevated Auto opt-in, and 20-turn Auto window note", () => {
    const lowEffectImpact = [
      {
        hint_id: "phrase:static_hummed",
        category: "phrase" as const,
        label: "'static hummed'",
        target_term: "static hummed",
        source: "manual" as const,
        status: "cooldown" as const,
        verdict: "low_effect" as const,
        before_hits: 2,
        before_turns: 3,
        after_hits: 3,
        after_turns: 3,
        guided_turn_depths: [2, 3, 4],
        hit_while_guided_depths: [2, 3, 4],
        cooldown_remaining_turns: 4,
      },
    ];

    // 1. Unknown context -> neutral "Actor Samplers" fallback (no false DRY/XTC claim)
    const unknownHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidanceImpactPanel impacts={lowEffectImpact} onOpenSettings={vi.fn()} />
    );
    expect(unknownHtml).toContain("Actor Samplers");
    expect(unknownHtml).not.toContain("DRY/XTC");

    // 2. Ollama native -> "Tune Actor Samplers"
    const ollamaHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidanceImpactPanel
        impacts={lowEffectImpact}
        onOpenSettings={vi.fn()}
        actorSamplerContext={{ providerType: "ollama", model: "qwen2.5:14b" }}
      />
    );
    expect(ollamaHtml).toContain("Tune Actor Samplers");

    // 3. Probed Claude on OpenRouter (0 repetition parameters) -> Enable Auto Mode / Try Strict / muted note
    const claudeAutoOffHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidanceImpactPanel
        impacts={lowEffectImpact}
        onOpenSettings={vi.fn()}
        onEnableAutoMode={vi.fn()}
        actorSamplerContext={{
          providerType: "openrouter",
          model: "anthropic/claude-3.7-sonnet",
          supportedParameters: ["temperature", "max_tokens"],
        }}
        autoModeEnabled={false}
      />
    );
    expect(claudeAutoOffHtml).toContain("Enable Auto Mode");
    expect(claudeAutoOffHtml).not.toContain("Try Actor Samplers (DRY/XTC)");
    expect(claudeAutoOffHtml).not.toContain("Tune Actor Samplers");

    const claudeBalancedHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidanceImpactPanel
        impacts={lowEffectImpact}
        onOpenSettings={vi.fn()}
        onUpgradeAutoSensitivity={vi.fn()}
        actorSamplerContext={{
          providerType: "openrouter",
          model: "anthropic/claude-3.7-sonnet",
          supportedParameters: ["temperature", "max_tokens"],
        }}
        autoModeEnabled={true}
        autoSensitivity="balanced"
      />
    );
    expect(claudeBalancedHtml).toContain("Try Strict Auto Mode");

    const claudeStrictHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseGuidanceImpactPanel
        impacts={lowEffectImpact}
        onOpenSettings={vi.fn()}
        actorSamplerContext={{
          providerType: "openrouter",
          model: "anthropic/claude-3.7-sonnet",
          supportedParameters: ["temperature", "max_tokens"],
        }}
        autoModeEnabled={true}
        autoSensitivity="strict"
      />
    );
    expect(claudeStrictHtml).toContain(
      "Active model ignores repetition samplers — adjust temperature or prompt"
    );
    expect(claudeStrictHtml).toContain("Model Settings");

    // 4. Unprobed Claude (supportedParameters: null) -> falls through cleanly without Tune/DRY/XTC
    const unprobedClaudeAction = resolveActorSamplerCta({
      actorContext: {
        providerType: "openrouter",
        model: "anthropic/claude-3.7-sonnet",
        supportedParameters: null,
      },
      autoModeEnabled: false,
      autoSensitivity: "balanced",
      hasOnOpenSettings: true,
      hasOnEnableAutoMode: true,
      hasOnUpgradeSensitivity: true,
    });
    expect(unprobedClaudeAction).toEqual({
      kind: "enable_auto",
      label: "Enable Auto Mode",
    });

    // 4b. Unknown providerType (even with a Claude model name) -> neutral "Actor Samplers" fallback (never defaults to ollama)
    expect(
      resolveActorSamplerCta({
        actorContext: {
          providerType: null,
          model: "anthropic/claude-3.7-sonnet",
        },
        autoModeEnabled: false,
        autoSensitivity: "balanced",
        hasOnOpenSettings: true,
        hasOnEnableAutoMode: true,
        hasOnUpgradeSensitivity: true,
      })
    ).toEqual({
      kind: "open_settings",
      label: "Actor Samplers",
    });

    // 5. Elevated status + Auto Off in ContextHealthProseTab renders 1-click Enable Auto Mode callout (negative: Auto On or Mild hides it)
    const elevatedCalloutHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        proseVarietyAuto={{
          autoModeEnabled: false,
          autoSensitivity: "balanced",
          onToggleAutoMode: vi.fn(),
        }}
        initialDiagnostics={SAMPLE_ELEVATED_REPORT}
      />
    );
    expect(elevatedCalloutHtml).toContain("prose-auto-elevated-callout");
    expect(elevatedCalloutHtml).toContain("Enable Auto Mode");

    const elevatedAutoOnHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        proseVarietyAuto={{
          autoModeEnabled: true,
          autoSensitivity: "balanced",
          onToggleAutoMode: vi.fn(),
        }}
        initialDiagnostics={SAMPLE_ELEVATED_REPORT}
      />
    );
    expect(elevatedAutoOnHtml).not.toContain("prose-auto-elevated-callout");

    const mildAutoOffHtml = ReactDOMServer.renderToStaticMarkup(
      <ContextHealthProseTab
        campaignId="camp_1"
        proseVarietyAuto={{
          autoModeEnabled: false,
          autoSensitivity: "balanced",
          onToggleAutoMode: vi.fn(),
        }}
        initialDiagnostics={{
          ...SAMPLE_ELEVATED_REPORT,
          overall_status: "mild",
        }}
      />
    );
    expect(mildAutoOffHtml).not.toContain("prose-auto-elevated-callout");

    // 6. ProseAutoModeBar displays trailing 20-turn note only when autoModeEnabled && selectedWindow !== 20
    const window10Html = ReactDOMServer.renderToStaticMarkup(
      <ProseAutoModeBar
        autoModeEnabled={true}
        autoSensitivity="balanced"
        activeAutoCount={1}
        snoozedHints={[]}
        activeDepth={10}
        selectedWindow={10}
      />
    );
    expect(window10Html).toContain(
      "Auto Mode stages hints from the trailing 20 turns"
    );

    const window35Html = ReactDOMServer.renderToStaticMarkup(
      <ProseAutoModeBar
        autoModeEnabled={true}
        autoSensitivity="balanced"
        activeAutoCount={1}
        snoozedHints={[]}
        activeDepth={35}
        selectedWindow={35}
      />
    );
    expect(window35Html).toContain(
      "Auto Mode stages hints from the trailing 20 turns"
    );

    const window10AutoOffHtml = ReactDOMServer.renderToStaticMarkup(
      <ProseAutoModeBar
        autoModeEnabled={false}
        autoSensitivity="balanced"
        activeAutoCount={0}
        snoozedHints={[]}
        activeDepth={10}
        selectedWindow={10}
      />
    );
    expect(window10AutoOffHtml).not.toContain(
      "Auto Mode stages hints from the trailing 20 turns"
    );

    const window20Html = ReactDOMServer.renderToStaticMarkup(
      <ProseAutoModeBar
        autoModeEnabled={true}
        autoSensitivity="balanced"
        activeAutoCount={1}
        snoozedHints={[]}
        activeDepth={20}
        selectedWindow={20}
      />
    );
    expect(window20Html).not.toContain(
      "Auto Mode stages hints from the trailing 20 turns"
    );
  });
});
