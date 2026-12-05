import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CharacterRecord,
  LlmCallTelemetry,
  ModelProfile,
  ModelRoutingConfig,
  ModelRoutingRule,
  NeighborLocationView,
  TurnNodeRecord,
  TurnRoutingDecision,
  TurnTelemetry,
} from "../../types";
import { STARTER_ROUTING_TEMPLATES } from "../../types";
import { ProvidersProvider } from "../providers/ProvidersContext";
import { ModelRoutingPanel } from "../auth/ModelRoutingPanel";
import {
  RoutingRuleEditorModal,
  handleRoutingRuleFormSubmit,
} from "../auth/RoutingRuleEditorModal";
import routingRuleEditorSource from "../auth/RoutingRuleEditorModal.tsx?raw";
import { InfoTooltip } from "../shared/InfoTooltip";
import { TurnProseModelPill } from "../chat/TurnProseModelPill";
import { ChatComposer } from "../chat/ChatComposer";
import { ChapterCreateModal } from "../story/ChapterCreateModal";
import { ChapterRegenPanel } from "../story/ChapterSubpanels";
import {
  buildChapterRouteOptions,
  formatChapterRouteBadgeLabel,
  parseChapterRouteSelection,
} from "../story/chapterHelpers";
import {
  applyRoutingRuleSave,
  createBlankRoutingRule,
  formatRoutingSourceLabel,
  formatStickyRouteStatusText,
  instantiateRuleFromTemplate,
  isNonPrimaryRoutingDecision,
  reorderRoutingRules,
  shouldWarnMirroredClerk,
} from "../chat/routingHelpers";

const DEFAULT_ACTOR: ModelProfile = {
  provider_id: "prov-sys",
  model: "primary-actor-12b",
  temperature: 0.75,
  max_tokens: 1024,
  keep_alive_minutes: 30,
  context_size: 16384,
  timeout_seconds: 60,
};

const DEFAULT_CLERK: ModelProfile = {
  provider_id: "prov-sys",
  model: "primary-clerk-8b",
  temperature: 0.2,
  max_tokens: 768,
  keep_alive_minutes: 30,
  context_size: 8192,
  run_on_cpu: false,
  timeout_seconds: 60,
};

function makeRule(overrides: Partial<ModelRoutingRule> = {}): ModelRoutingRule {
  return {
    id: "rule_mature",
    name: "Mature / Intimate",
    enabled: true,
    condition: "Consensual adult romance or physical intimacy.",
    confidence_threshold: 0.7,
    fast_trigger_keywords: ["intimate"],
    fast_trigger_narrative_modes: [],
    actor_profile: {
      provider_id: "prov-sys",
      model: "spicy-actor-24b",
      temperature: 0.85,
      max_tokens: 1400,
      keep_alive_minutes: 30,
      context_size: 16384,
      timeout_seconds: 60,
    },
    scope: "actor_and_clerk",
    clerk_profile: null,
    cooldown_turns: 2,
    prompt_addendum: "Write with sensory specificity.",
    strict_no_primary_fallback: true,
    ...overrides,
  };
}

function makeTurn(routing?: TurnRoutingDecision | null): TurnNodeRecord {
  const call: LlmCallTelemetry = {
    phase: "phase4_prose",
    label: "Prose: Mira",
    model: routing?.actor_model ?? "primary-actor-12b",
    provider_type: "ollama",
    provider_id: "prov-sys",
    provider_name: "Home GPU",
    provider_color: routing?.actor_provider_color ?? "purple",
    prompt_tokens: 1500,
    completion_tokens: 240,
    usage_source: "exact",
    context_ceiling: 16384,
    finish_reason: "stop",
    retries: 0,
    duration_ms: 1200,
    ttft_ms: 210,
    eval_duration_ms: 990,
    cost_usd: null,
  };
  const telemetry: TurnTelemetry = {
    overall_status: "healthy",
    total_prompt_tokens: 1500,
    total_completion_tokens: 240,
    usage_source: "exact",
    phase5_pending: false,
    phases: {
      phase1_pre: {
        phase: "phase1_pre",
        status: "healthy",
        call_count: 0,
        peak_prompt_tokens: 0,
        total_prompt_tokens: 0,
        total_completion_tokens: 0,
        usage_source: "exact",
        truncated_output: false,
        calls: [],
      },
      phase4_prose: {
        phase: "phase4_prose",
        status: "healthy",
        call_count: 1,
        peak_prompt_tokens: 1500,
        total_prompt_tokens: 1500,
        total_completion_tokens: 240,
        context_ceiling: 16384,
        usage_source: "exact",
        truncated_output: false,
        calls: [call],
      },
    },
  };
  const ws = {
    turn_id: "turn-1",
    active_location_id: "loc-1",
    world_timestamp: "Day 1, 20:00",
    scene_flags: [],
    campaign_elapsed_minutes: 5,
    visited_location_ids: ["loc-1"],
    parties: [],
  };
  const cs = {
    turn_id: "turn-1",
    character_id: "char-1",
    current_location_id: "loc-1",
    mood_label: "focused",
    valence: 0,
    arousal: 0.2,
    active_want: "Speak",
    active_plan: "Listen",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  };
  return {
    id: "turn-1",
    campaign_id: "camp-1",
    parent_turn_id: "turn-0",
    depth_index: 1,
    actor_id: "char-1",
    user_message: "Test turn",
    raw_prose: "Test prose",
    cognition: {
      recall: "Recall",
      feeling: "focused",
      want: "Speak",
      plan: "Listen",
      valence: 0,
      arousal: 0.2,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
      active_speaker_id: "char-1",
      speaker_order: ["char-1"],
    },
    world_snapshot: ws,
    character_state: cs,
    character_states: { "char-1": cs },
    recalled_items: [],
    telemetry,
    routing: routing ?? null,
    created_at: "2026-01-01T00:00:00Z",
  };
}

const CHAR_STUB: CharacterRecord = {
  id: "char-1",
  version: 1,
  world_id: "world-1",
  name: "Mira",
  tagline: "Courier",
  physical_appearance: "",
  core_persona: "",
  communication_style: [],
  quirks_flaws: [],
  moral_code: [],
  baseline_psyche: {
    mood_label: "calm",
    valence: 0,
    arousal: 0.2,
    core_drive: "",
    core_fear: "",
    default_want: "",
    default_plan: "",
  },
  voice_anchors: [],
  equipped: [],
  inventory: [],
  memory_shards: [],
  initial_message: "",
  tags: [],
  creator: "test",
  creator_notes: "",
  portraits: {},
  gallery: [],
  created_at: "2026-01-01T00:00:00Z",
};

describe("Situational model routing helpers & SSR UI", () => {
  it("instantiates starter templates, reorders rules, and formats labels cleanly", () => {
    const first = instantiateRuleFromTemplate(
      STARTER_ROUTING_TEMPLATES[0],
      DEFAULT_ACTOR
    );
    const second = instantiateRuleFromTemplate(
      STARTER_ROUTING_TEMPLATES[1],
      DEFAULT_ACTOR
    );
    expect(first.name).toBe("Mature / Intimate");
    expect(first.actor_profile.model).toBe("primary-actor-12b");
    expect(second.name).toBe("Gritty Violence & Horror");

    const movedDown = reorderRoutingRules([first, second], 0, "down");
    expect(movedDown.map((r) => r.name)).toEqual([
      "Gritty Violence & Horror",
      "Mature / Intimate",
    ]);

    expect(formatRoutingSourceLabel("classifier_phase1")).toBe("Phase 1 Classifier");
    expect(formatRoutingSourceLabel("sticky_cooldown")).toBe("Scene Cooldown");
    expect(
      isNonPrimaryRoutingDecision({
        source: "primary",
        scope: "actor_only",
        reason: "",
        sticky_cooldown_remaining: 0,
        fallback_triggered: false,
        actor_model: "primary",
        clerk_swapped: false,
      })
    ).toBe(false);

    const routedDecision: TurnRoutingDecision = {
      source: "fast_trigger",
      rule_id: first.id,
      rule_name: first.name,
      scope: "actor_and_clerk",
      confidence: 1,
      reason: "Matched keyword",
      sticky_cooldown_remaining: 2,
      fallback_triggered: false,
      actor_model: "spicy-actor-24b",
      clerk_swapped: true,
    };
    expect(isNonPrimaryRoutingDecision(routedDecision)).toBe(true);
    expect(formatStickyRouteStatusText(routedDecision)).toBe(
      "Routed: Mature / Intimate · 2 turns left"
    );

    expect(shouldWarnMirroredClerk(makeRule({ scope: "actor_only" }), true)).toBe(
      true
    );
    expect(
      shouldWarnMirroredClerk(
        makeRule({ scope: "actor_and_clerk", clerk_profile: null }),
        true
      )
    ).toBe(false);
  });

  it("renders ModelRoutingPanel in admin/user states including rule cards & locked notice", () => {
    const config: ModelRoutingConfig = {
      enabled: true,
      classifier_profile: null,
      fallback_rule_id: "rule_mature",
      rules: [makeRule()],
    };
    const html = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ModelRoutingPanel
          scope="user"
          config={config}
          onChange={() => {}}
          defaultActorProfile={DEFAULT_ACTOR}
          defaultClerkProfile={DEFAULT_CLERK}
          clerkMirrorsActor={false}
          isLocked={false}
        />
      </ProvidersProvider>
    );
    expect(html).toContain("Situational Model Routing");
    expect(html).toContain("Mature / Intimate");
    expect(html).toContain("routing-badge--strict");
    expect(html).toContain(
      "Strict: outranks non-strict rules, resists non-strict cooldown preemption, and never falls back to Primary"
    );
    expect(html).toContain("ui-info-tooltip__trigger");
    expect(html).toContain("Test Rules Sandbox");

    const lockedHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ModelRoutingPanel
          scope="user"
          config={config}
          onChange={() => {}}
          defaultActorProfile={DEFAULT_ACTOR}
          defaultClerkProfile={DEFAULT_CLERK}
          clerkMirrorsActor={false}
          isLocked={true}
        />
      </ProvidersProvider>
    );
    expect(lockedHtml).toContain('disabled=""');

    // Disabled panel collapses body, displays saved-rule pill + header Reset Routing when onReset provided
    const disabledConfig: ModelRoutingConfig = {
      enabled: false,
      classifier_profile: null,
      fallback_rule_id: null,
      rules: [makeRule()],
    };
    const disabledHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <ModelRoutingPanel
          scope="user"
          config={disabledConfig}
          onChange={() => {}}
          defaultActorProfile={DEFAULT_ACTOR}
          defaultClerkProfile={DEFAULT_CLERK}
          clerkMirrorsActor={false}
          isLocked={false}
          onReset={() => {}}
        />
      </ProvidersProvider>
    );
    expect(disabledHtml).toContain("Situational Model Routing");
    expect(disabledHtml).toContain("1 rule saved");
    expect(disabledHtml).toContain("Reset Routing");
    expect(disabledHtml).toContain('class="btn btn-sm routing-reset-btn"');
    expect(disabledHtml).toContain("Reset routing settings to system defaults");
    expect(disabledHtml).not.toContain("Classifier Execution");
    expect(disabledHtml).not.toContain("Test Rules Sandbox");
  });

  it("uses 3-turn cooldown defaults (except High-Stakes Climax = 1) and supports draft-only rule creation", () => {
    const blank = createBlankRoutingRule(DEFAULT_ACTOR);
    expect(blank.cooldown_turns).toBe(3);
    const tplCooldowns = Object.fromEntries(
      STARTER_ROUTING_TEMPLATES.map((t) => [t.template_key, t.cooldown_turns])
    );
    expect(tplCooldowns).toEqual({
      mature_intimate: 3,
      gritty_violence_horror: 3,
      dark_themes_moral_dilemmas: 3,
      high_stakes_climax: 1,
    });

    const existing = makeRule({ id: "r1", name: "Existing" });
    const created = applyRoutingRuleSave([existing], "create", blank);
    expect(created).toHaveLength(2);
    expect(created[1].id).toBe(blank.id);

    const edited = applyRoutingRuleSave(
      created,
      "edit",
      { ...existing, name: "Renamed" }
    );
    expect(edited).toHaveLength(2);
    expect(edited[0].name).toBe("Renamed");

    const addModalHtml = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <RoutingRuleEditorModal
          rule={blank}
          isNew={true}
          scope="user"
          defaultActorProfile={DEFAULT_ACTOR}
          defaultClerkProfile={DEFAULT_CLERK}
          clerkMirrorsActor={false}
          onSave={() => {}}
          onClose={() => {}}
        />
      </ProvidersProvider>
    );
    expect(addModalHtml).toContain("Add Routing Rule");
    expect(addModalHtml).toContain("Save Rule");
  });

  it("renders RoutingRuleEditorModal framed with sliders, tooltips, external warning, and collapsed Advanced", () => {
    const rule = makeRule({
      scope: "actor_only",
      fast_trigger_keywords: ["intimate", "kiss"],
      prompt_addendum: "Sensory warmth.",
    });
    const html = ReactDOMServer.renderToStaticMarkup(
      <ProvidersProvider>
        <RoutingRuleEditorModal
          rule={rule}
          scope="user"
          defaultActorProfile={DEFAULT_ACTOR}
          defaultClerkProfile={DEFAULT_CLERK}
          clerkMirrorsActor={true}
          onSave={() => {}}
          onClose={() => {}}
        />
      </ProvidersProvider>
    );
    expect(html).toContain("modal-backdrop routing-rule-backdrop");
    expect(html).toContain("modal-panel routing-rule-modal");
    expect(html).toContain("modal-sheet-form");
    expect(html).toContain("modal-body routing-rule-form");
    expect(html).toContain("modal-footer");
    // Sliders for Confidence Threshold + Actor Temperature + Max Tokens + Context size (fallback default is local Ollama)
    expect(html).toContain("Confidence Threshold");
    expect(html).toContain("Temperature");
    expect(html).toContain("Max Tokens");
    expect(html).toContain("Context size (num_ctx)");
    expect(html).toContain('class="nsf"');
    // Collapsed Advanced disclosure with live summary and visible mirrored Clerk warning outside
    expect(html).toContain('class="disclosure-header"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("Actor only · 2 keywords · Addendum");
    expect(html).toContain("Clerk currently mirrors your Primary Actor.");
    // InfoTooltip inline bubbles
    const tipHtml = ReactDOMServer.renderToStaticMarkup(
      <InfoTooltip text="Helpful hint inside tooltip" />
    );
    expect(tipHtml).toContain('type="button"');
    expect(tipHtml).toContain('role="tooltip"');
    expect(tipHtml).toContain("Helpful hint inside tooltip");
  });

  it("renders TurnProseModelPill routed badge & open popover routing details without breaking primary state", () => {
    const primaryTurn = makeTurn(null);
    const primaryHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnProseModelPill
        turn={primaryTurn}
        isOpen={false}
        onToggle={() => {}}
        onClose={() => {}}
      />
    );
    expect(primaryHtml).not.toContain("turn-model-pill--routed");

    const routedDecision: TurnRoutingDecision = {
      source: "classifier_phase1",
      rule_id: "rule_mature",
      rule_name: "Mature / Intimate",
      scope: "actor_and_clerk",
      confidence: 0.91,
      reason: "Matched intimacy scene.",
      sticky_cooldown_remaining: 2,
      fallback_triggered: true,
      fallback_reason: "Primary refused content filter.",
      actor_model: "spicy-actor-24b",
      clerk_swapped: true,
    };
    const routedTurn = makeTurn(routedDecision);
    const routedHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnProseModelPill
        turn={routedTurn}
        routing={routedDecision}
        isOpen={true}
        onToggle={() => {}}
        onClose={() => {}}
      />
    );
    expect(routedHtml).toContain("turn-model-pill--routed");
    expect(routedHtml).toContain("Situational Routing");
    expect(routedHtml).toContain("Mature / Intimate");
    expect(routedHtml).toContain("Phase 1 Classifier (91%)");
    expect(routedHtml).toContain("Actor + Clerk");
    expect(routedHtml).toContain("Primary refused content filter.");
  });

  it("renders ChatComposer sticky route pill & Route selector only when routing is active", () => {
    const baseProps = {
      composerBarRef: { current: null },
      narratorBtnRef: { current: null },
      exitsBtnRef: { current: null },
      textareaRef: { current: null },
      character: CHAR_STUB,
      editingTurn: null,
      activeTray: "none" as const,
      setActiveTray: () => {},
      activePopover: "none" as const,
      setActivePopover: () => {},
      customDirectiveText: "",
      setCustomDirectiveText: () => {},
      presentCharacters: [CHAR_STUB],
      allCampaignCharacters: [CHAR_STUB],
      presentCharacterIds: [CHAR_STUB.id],
      stagedChoices: {},
      activeChoiceCharId: "",
      setActiveChoiceCharId: () => {},
      activeCharRecord: CHAR_STUB,
      totalStagedOptionsCount: 0,
      diceMode: "auto" as const,
      setDiceMode: () => {},
      diceOverride: "",
      setDiceOverride: () => {},
      hasActiveGates: false,
      choicePreview: null,
      choiceSlashWarning: null,
      decomposedInput: {
        raw_message: "",
        public_text: "",
        whispers: [],
        whispers_by_character_id: {},
        remote_whispers: [],
      },
      mentionPickerOpen: false,
      setMentionPickerOpen: () => {},
      mentionQuery: "",
      mentionSelectedIndex: 0,
      setMentionSelectedIndex: () => {},
      filteredMentionCharacters: [],
      inputText: "",
      setInputText: () => {},
      isBusy: false,
      magicWand: {
        isAvailable: false,
        isGenerating: false,
        hasReverted: false,
        canUndo: false,
        generate: async () => {},
        undo: () => {},
        reset: () => {},
        error: null,
        dismissError: () => {},
      } as never,
      neighborLocations: [] as NeighborLocationView[],
      handleSelectMention: () => {},
      handleRemoveMentionChip: () => {},
      checkAndTriggerMention: () => {},
      handleInvokeNarrator: () => {},
      handleQuickExit: () => {},
      handleSendCustomDirective: () => {},
      handleClearAllChoices: () => {},
      handleClearCharChoices: () => {},
      handleSetDC: () => {},
      handleAddOption: () => {},
      handleUpdateOption: () => {},
      handleRemoveOption: () => {},
      handleCancelEdit: () => {},
      handleSend: () => {},
    };

    const disabledHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatComposer {...baseProps} routingConfig={{ enabled: false, rules: [] }} />
    );
    expect(disabledHtml).not.toContain("composer-sticky-route-bar");
    expect(disabledHtml).not.toContain("Situational Route");

    // Global kill switch hides route controls even if campaign previously saved pinned state
    const disabledPinnedHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatComposer
        {...baseProps}
        routingConfig={{ enabled: false, rules: [makeRule()] }}
        campaignRoutingMode="pinned"
        pinnedRoutingRuleId="rule_mature"
      />
    );
    expect(disabledPinnedHtml).not.toContain("Situational Route");
    expect(disabledPinnedHtml).not.toContain("Pin: Mature / Intimate");

    const stickyHtml = ReactDOMServer.renderToStaticMarkup(
      <ChatComposer
        {...baseProps}
        routingConfig={{ enabled: true, rules: [makeRule()] }}
        campaignRoutingMode="auto"
        activeStickyRouting={{
          source: "classifier_phase1",
          rule_id: "rule_mature",
          rule_name: "Mature / Intimate",
          scope: "actor_and_clerk",
          confidence: 0.9,
          reason: "Matched",
          sticky_cooldown_remaining: 2,
          fallback_triggered: false,
          actor_model: "spicy-actor-24b",
          clerk_swapped: true,
        }}
      />
    );
    expect(stickyHtml).toContain("Routed: Mature / Intimate");
    expect(stickyHtml).toContain("2 turns left");
    expect(stickyHtml).toContain("Return to Primary");
    expect(stickyHtml).toContain("Route: Auto");
  });

  it("renders View Routing shortcut on TurnProseModelPill when routing enabled or turn has diagnostics", () => {
    const turnWithMeta = makeTurn({
      source: "primary",
      rule_id: null,
      rule_name: null,
      scope: "actor_only",
      confidence: null,
      reason: "Evaluated rules.",
      sticky_cooldown_remaining: 0,
      fallback_triggered: false,
      actor_model: "primary-actor-12b",
      clerk_swapped: false,
      classifier_mode: "standalone",
    });

    const hiddenHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnProseModelPill
        turn={makeTurn(null)}
        routingConfig={{ enabled: false, rules: [] }}
        isOpen={true}
        onToggle={() => {}}
        onClose={() => {}}
        onInspectFullTelemetry={() => {}}
      />
    );
    expect(hiddenHtml).not.toContain("View Routing");

    const shownHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnProseModelPill
        turn={turnWithMeta}
        routingConfig={{ enabled: false, rules: [] }}
        isOpen={true}
        onToggle={() => {}}
        onClose={() => {}}
        onInspectFullTelemetry={() => {}}
      />
    );
    expect(shownHtml).toContain("View Routing");
  });

  it("builds non-redundant chapter route options and renders ChapterCreateModal / ChapterRegenPanel route selectors", () => {
    const chapterActor: ModelProfile = {
      ...DEFAULT_ACTOR,
      model: "literary-novelist-24b",
    };
    const defaults = {
      chapterActorProfile: chapterActor,
      primaryActorModel: "primary-actor-12b",
    };

    expect(parseChapterRouteSelection("auto")).toEqual({
      routingMode: "auto",
      routingRuleId: null,
    });
    expect(parseChapterRouteSelection("chapter_default")).toEqual({
      routingMode: "chapter_default",
      routingRuleId: null,
    });
    expect(parseChapterRouteSelection("primary")).toEqual({
      routingMode: "primary",
      routingRuleId: null,
    });
    expect(parseChapterRouteSelection("rule_mature")).toEqual({
      routingMode: "rule",
      routingRuleId: "rule_mature",
    });

    expect(
      formatChapterRouteBadgeLabel(undefined, false, defaults)
    ).toBe("Route: Chapter Default (literary-novelist-24b)");
    expect(
      formatChapterRouteBadgeLabel(
        {
          source: "chapter_default",
          rule_id: null,
          rule_name: null,
          scope: "actor_only",
          confidence: null,
          reason: "",
          sticky_cooldown_remaining: 0,
          fallback_triggered: false,
          actor_model: "literary-novelist-24b",
          clerk_swapped: false,
        },
        false,
        defaults
      )
    ).toBe("Route: Chapter Default (literary-novelist-24b)");

    // Routing off + chapter override set -> only Chapter Default (value=auto) and Force Primary Model
    const offOpts = buildChapterRouteOptions(
      { enabled: false, rules: [makeRule()] },
      defaults
    );
    expect(offOpts.map((o) => o.value)).toEqual(["auto", "primary"]);
    expect(offOpts[0].label).toContain("Chapter Default (literary-novelist-24b)");

    // Routing on + chapter override set -> Auto, Chapter Default, Primary, and enabled rules
    const onOpts = buildChapterRouteOptions(
      { enabled: true, rules: [makeRule()] },
      defaults
    );
    expect(onOpts.map((o) => o.value)).toEqual([
      "auto",
      "chapter_default",
      "primary",
      "rule_mature",
    ]);

    const tRoot = makeTurn(null);
    const t1: TurnNodeRecord = { ...makeTurn(null), id: "turn_1", depth_index: 1 };
    const createHtml = ReactDOMServer.renderToStaticMarkup(
      <ChapterCreateModal
        isOpen={true}
        campaignId="camp_1"
        turns={[tRoot, t1]}
        chapters={[]}
        routingConfig={{ enabled: true, rules: [makeRule()] }}
        chapterModelDefaults={defaults}
        onClose={() => {}}
        onCreateAndStream={() => {}}
        onCreatedManual={() => {}}
      />
    );
    expect(createHtml).toContain("Chapter Default (literary-novelist-24b)");
    expect(createHtml).toContain("Force Primary Model (primary-actor-12b)");
    expect(createHtml).toContain("Rule: Mature / Intimate (spicy-actor-24b)");

    const regenHtml = ReactDOMServer.renderToStaticMarkup(
      <ChapterRegenPanel
        selectedChapter={{
          id: "ch_1",
          campaign_id: "camp_1",
          chapter_number: 1,
          title: "Rain",
          summary: "",
          novel_prose: "Text",
          start_turn_id: "turn_0",
          end_turn_id: "turn_1",
          start_turn_depth: 0,
          end_turn_depth: 1,
          turn_count: 2,
          pov_mode: "third_person",
          length_preset: "standard",
          steering_note: "",
          status: "ready",
          error_message: null,
          user_edited: false,
          is_latest_on_branch: true,
          prose_model_name: null,
          created_at: "2026-12-01T00:00:00Z",
          updated_at: "2026-12-01T00:00:00Z",
        }}
        routingConfig={{ enabled: false, rules: [] }}
        chapterModelDefaults={defaults}
        regenPov="third_person"
        regenLength="standard"
        regenSteering=""
        regenKeepTitle={false}
        regenRouteOverride="auto"
        confirmOverwriteEdits={false}
        onChangePov={() => {}}
        onChangeLength={() => {}}
        onChangeSteering={() => {}}
        onChangeKeepTitle={() => {}}
        onChangeRouteOverride={() => {}}
        onChangeConfirmOverwrite={() => {}}
        onCancel={() => {}}
        onStartGeneration={() => {}}
      />
    );
    expect(regenHtml).toContain("Chapter Default (literary-novelist-24b)");
    expect(regenHtml).toContain("Force Primary Model (primary-actor-12b)");
    expect(regenHtml).not.toContain("Auto (Inherit turns / Classify)");

    // classificationDeferred=true must win over baseline decision (no dead code)
    const deferredBaselineDecision: TurnRoutingDecision = {
      source: "chapter_default",
      rule_id: null,
      rule_name: null,
      scope: "actor_only",
      confidence: null,
      reason: "",
      sticky_cooldown_remaining: 0,
      fallback_triggered: false,
      actor_model: "literary-novelist-24b",
      clerk_swapped: false,
    };
    expect(
      formatChapterRouteBadgeLabel(deferredBaselineDecision, true, defaults)
    ).toBe("Route: Auto-detect (fallback: literary-novelist-24b)");
    expect(
      formatChapterRouteBadgeLabel(
        { ...deferredBaselineDecision, source: "primary", actor_model: "primary-actor-12b" },
        true,
        { primaryActorModel: "primary-actor-12b" }
      )
    ).toBe("Route: Auto-detect at generation start");

    // Manual override to chapter_default shows Manual Override instead of Primary Model
    expect(
      formatChapterRouteBadgeLabel(
        {
          source: "turn_override",
          rule_id: null,
          rule_name: null,
          scope: "actor_only",
          confidence: null,
          reason: "Manual selection of Chapter Novelization model.",
          sticky_cooldown_remaining: 0,
          fallback_triggered: false,
          actor_model: "literary-novelist-24b",
          clerk_swapped: false,
        },
        false,
        defaults
      )
    ).toBe("Route: literary-novelist-24b (Manual Override)");

    expect(
      formatChapterRouteBadgeLabel(
        {
          source: "turn_override",
          rule_id: null,
          rule_name: null,
          scope: "actor_only",
          confidence: null,
          reason: "Manual override to Primary model for chapter.",
          sticky_cooldown_remaining: 0,
          fallback_triggered: false,
          actor_model: "primary-actor-12b",
          clerk_swapped: false,
        },
        false,
        defaults
      )
    ).toBe("Route: Primary Model (primary-actor-12b)");
  });

  it("stops React portal event propagation when submitting or closing RoutingRuleEditorModal", () => {
    const starter = instantiateRuleFromTemplate(
      STARTER_ROUTING_TEMPLATES[0],
      DEFAULT_ACTOR
    );
    const updatedDraft: ModelRoutingRule = {
      ...starter,
      name: "  Custom Starter Rule  ",
      condition: "  Intimate scene  ",
      prompt_addendum: "  Keep tone warm.  ",
      actor_profile: {
        ...starter.actor_profile,
        provider_id: "prov-alt",
        model: "chosen-model-24b",
      },
    };

    const preventDefault = vi.fn();
    const stopPropagation = vi.fn();
    const onSave = vi.fn();

    handleRoutingRuleFormSubmit(
      { preventDefault, stopPropagation },
      {
        formInvalid: false,
        draft: updatedDraft,
        useCustomClerk: false,
        defaultClerkProfile: DEFAULT_CLERK,
        onSave,
      }
    );

    expect(preventDefault).toHaveBeenCalledTimes(1);
    expect(stopPropagation).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        id: starter.id,
        name: "Custom Starter Rule",
        condition: "Intimate scene",
        prompt_addendum: "Keep tone warm.",
        clerk_profile: null,
        actor_profile: expect.objectContaining({
          provider_id: "prov-alt",
          model: "chosen-model-24b",
        }),
      })
    );

    // Invalid form submissions must still block portal bubbling to AdminModelsTab's outer <form>
    const invalidPreventDefault = vi.fn();
    const invalidStopPropagation = vi.fn();
    const invalidOnSave = vi.fn();

    handleRoutingRuleFormSubmit(
      {
        preventDefault: invalidPreventDefault,
        stopPropagation: invalidStopPropagation,
      },
      {
        formInvalid: true,
        draft: updatedDraft,
        useCustomClerk: false,
        defaultClerkProfile: DEFAULT_CLERK,
        onSave: invalidOnSave,
      }
    );

    expect(invalidPreventDefault).toHaveBeenCalledTimes(1);
    expect(invalidStopPropagation).toHaveBeenCalledTimes(1);
    expect(invalidOnSave).not.toHaveBeenCalled();

    // Ensure modal source wires <form onSubmit={handleSubmit}> -> handleRoutingRuleFormSubmit and stops backdrop clicks
    expect(routingRuleEditorSource).toContain("onSubmit={handleSubmit}");
    expect(routingRuleEditorSource).toContain("handleRoutingRuleFormSubmit(e,");
    expect(routingRuleEditorSource).toMatch(
      /routing-rule-backdrop[\s\S]*?e\.stopPropagation\(\);\s*onClose\(\);/
    );
  });
});
