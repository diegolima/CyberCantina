import type {
  AgentDispatchMode,
  DisclosureDetectionMode,
  EffectiveWarning,
  ModelProfile,
  ModelRoutingConfig,
  ProfileModelSettingsResponse,
  ProseSamplerConfig,
  ReasoningEffort,
  UserModelSettingsPayload,
} from "../types";
import { normalizeReasoningEffort } from "./reasoningEffort";
import { canonicalizeSamplers, cloneSamplers, samplersEqual } from "./samplerPresets";

export type ProfileTopTab = "appearance" | "preferences" | "account";
export type ProfilePrefSubTab = "providers" | "models" | "prompts" | "behavior";
export type ProfileInitialTab =
  | "identity"
  | "account"
  | "appearance"
  | "preferences"
  | "models"
  | "prompts"
  | "behavior";
export type BehaviorIconKey = "dialogue" | "recaps" | "recall" | "engine" | "gm" | "chapters";

const FALLBACK_ACTOR_CONTEXT_SIZE = 12288;
const FALLBACK_CLERK_CONTEXT_SIZE = 8192;

export interface ProfileModelDraft {
  actorProviderId: string | null;
  actorModel: string;
  actorTemp: number;
  actorTokens: number;
  actorKeepAlive: number;
  actorContextSize: number;
  actorSamplers: ProseSamplerConfig | null;
  actorReasoningEffort: ReasoningEffort;
  clerkProviderId: string | null;
  clerkModel: string;
  clerkTemp: number;
  clerkTokens: number;
  clerkKeepAlive: number;
  clerkContextSize: number;
  clerkReasoningEffort: ReasoningEffort;
  clerkMirrorsActor: boolean;
  clerkRunOnCpu: boolean;
  workingMemoryTurns: number;
  minWorkingMemoryTurns: number;
  lodSummaryChunks: number;
  lodImportanceBonus: number;
  zone2BudgetSharePct: number;
  recallBudgetProseTokens: number;
  recallBudgetCognitionTokens: number;
  maxSceneFlags: number;
  agentDispatchMode: AgentDispatchMode;
  personaDisclosureMode: DisclosureDetectionMode;
  gmModelRole: "primary" | "clerk";
  gmTemperature: number;
  gmMaxTokens: number;
  gmToolsEnabled: boolean;
  gmReasoningEffort: ReasoningEffort;
  chapterActorProfile: ModelProfile | null;
  chapterMaxTokens: number;
  chapterContextSize: number | null;
  chapterTemperature: number;
  modelRouting: ModelRoutingConfig;
  activePromptPresetId: string | null;
}

export const EMPTY_MODEL_ROUTING_CONFIG: ModelRoutingConfig = {
  enabled: false,
  classifier_profile: null,
  fallback_rule_id: null,
  rules: [],
};

/** Create an empty initial ProfileModelDraft before profile settings finish loading. */
export function createInitialProfileDraft(
  actorContextSize = FALLBACK_ACTOR_CONTEXT_SIZE,
  clerkContextSize = FALLBACK_CLERK_CONTEXT_SIZE
): ProfileModelDraft {
  return {
    actorProviderId: null,
    actorModel: "",
    actorTemp: 0.75,
    actorTokens: 1024,
    actorKeepAlive: 30,
    actorContextSize,
    actorSamplers: null,
    actorReasoningEffort: "auto",
    clerkProviderId: null,
    clerkModel: "",
    clerkTemp: 0.2,
    clerkTokens: 768,
    clerkKeepAlive: 30,
    clerkContextSize,
    clerkReasoningEffort: "auto",
    clerkMirrorsActor: false,
    clerkRunOnCpu: false,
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
    gmReasoningEffort: "auto",
    chapterActorProfile: null,
    chapterMaxTokens: 4096,
    chapterContextSize: null,
    chapterTemperature: 0.7,
    activePromptPresetId: null,
    modelRouting: { ...EMPTY_MODEL_ROUTING_CONFIG, rules: [] },
  };
}

function cloneModelRouting(cfg?: ModelRoutingConfig | null): ModelRoutingConfig {
  if (!cfg) {
    return {
      enabled: false,
      classifier_profile: null,
      fallback_rule_id: null,
      rules: [],
    };
  }
  return {
    enabled: Boolean(cfg.enabled),
    classifier_profile: cfg.classifier_profile ? { ...cfg.classifier_profile } : null,
    fallback_rule_id: cfg.fallback_rule_id ?? null,
    rules: (cfg.rules ?? []).map((r) => ({
      ...r,
      fast_trigger_keywords: [...(r.fast_trigger_keywords ?? [])],
      fast_trigger_narrative_modes: [...(r.fast_trigger_narrative_modes ?? [])],
      actor_profile: {
        ...r.actor_profile,
        samplers: cloneSamplers(r.actor_profile.samplers),
      },
      clerk_profile: r.clerk_profile ? { ...r.clerk_profile } : null,
    })),
  };
}

export interface BehaviorCardMeta {
  id: BehaviorIconKey;
  title: string;
  subtitle: string;
  accent: string;
}

export const BEHAVIOR_CARD_META: readonly BehaviorCardMeta[] = [
  {
    id: "dialogue",
    title: "Recent Dialogue",
    subtitle: "Working Memory · Zone 3",
    accent: "var(--accent-cyan)",
  },
  {
    id: "recaps",
    title: "Story Recaps",
    subtitle: "Episodic Summaries · Zone 2",
    accent: "var(--accent-amber)",
  },
  {
    id: "recall",
    title: "Long-Term Recall",
    subtitle: "Vector Memory & Lore",
    accent: "var(--accent-purple, #a855f7)",
  },
  {
    id: "engine",
    title: "Scene State & Turn Engine",
    subtitle: "Simulation & Pipeline · Zone 4",
    accent: "var(--accent-emerald)",
  },
  {
    id: "gm",
    title: "GM Talk",
    subtitle: "Neuromancer · OOC Assistant",
    accent: "var(--accent-violet, #a78bfa)",
  },
  {
    id: "chapters",
    title: "Chapter Novelization",
    subtitle: "Prose LLM · Story Chapters",
    accent: "var(--accent-amber)",
  },
] as const;

/** Resolve the top-level ProfileModal tab, defaulting to Preferences and routing legacy "identity" to Account. */
export function resolveProfileInitialTab(
  initialTab?: ProfileInitialTab
): ProfileTopTab {
  if (initialTab === "account" || initialTab === "identity") {
    return "account";
  }
  if (initialTab === "appearance") {
    return "appearance";
  }
  return "preferences";
}

/** Return true when the caller explicitly requested a specific Preferences sub-tab. */
export function hasExplicitPrefSubTab(
  initialTab?: ProfileInitialTab,
  initialSubTab?: ProfilePrefSubTab
): boolean {
  return (
    initialSubTab !== undefined ||
    initialTab === "models" ||
    initialTab === "prompts" ||
    initialTab === "behavior"
  );
}

/** Resolve the Preferences sub-tab, defaulting to Providers when BYOP is enabled or Models otherwise (clamped in singleUserMode). */
export function resolveProfilePrefSubTab(opts: {
  initialTab?: ProfileInitialTab;
  initialSubTab?: ProfilePrefSubTab;
  allowUserProviders?: boolean;
  singleUserMode?: boolean;
}): ProfilePrefSubTab {
  if (opts.singleUserMode) {
    if (opts.initialSubTab === "behavior" || opts.initialTab === "behavior") {
      return "behavior";
    }
    return "prompts";
  }
  if (opts.initialSubTab) {
    return opts.initialSubTab;
  }
  if (
    opts.initialTab === "models" ||
    opts.initialTab === "prompts" ||
    opts.initialTab === "behavior"
  ) {
    return opts.initialTab;
  }
  return opts.allowUserProviders === false ? "models" : "providers";
}

/** Extract an editable ProfileModelDraft from a ProfileModelSettingsResponse (user overrides or defaults). */
export function extractDraftFromProfileSettings(
  data: ProfileModelSettingsResponse,
  opts?: { useDefaultsOnly?: boolean }
): ProfileModelDraft {
  const useDefaults = Boolean(opts?.useDefaultsOnly);
  const activeActor = useDefaults
    ? data.default_actor_profile
    : (data.user_actor_profile ?? data.default_actor_profile);
  const activeClerk = useDefaults
    ? data.default_clerk_profile
    : (data.user_clerk_profile ?? data.default_clerk_profile);

  return {
    actorProviderId: activeActor.provider_id ?? null,
    actorModel: activeActor.model,
    actorTemp: activeActor.temperature,
    actorTokens: activeActor.max_tokens,
    actorKeepAlive: activeActor.keep_alive_minutes ?? 30,
    actorContextSize:
      activeActor.context_size ??
      data.default_actor_profile.context_size ??
      FALLBACK_ACTOR_CONTEXT_SIZE,
    actorSamplers: cloneSamplers(activeActor.samplers),
    actorReasoningEffort: normalizeReasoningEffort(activeActor.reasoning_effort),
    clerkProviderId: activeClerk.provider_id ?? null,
    clerkModel: activeClerk.model,
    clerkTemp: activeClerk.temperature,
    clerkTokens: activeClerk.max_tokens,
    clerkKeepAlive: activeClerk.keep_alive_minutes ?? 30,
    clerkContextSize:
      activeClerk.context_size ??
      data.default_clerk_profile.context_size ??
      FALLBACK_CLERK_CONTEXT_SIZE,
    clerkReasoningEffort: normalizeReasoningEffort(activeClerk.reasoning_effort),
    clerkMirrorsActor: useDefaults
      ? (data.default_clerk_mirrors_actor ?? false)
      : (data.user_clerk_mirrors_actor ??
        data.default_clerk_mirrors_actor ??
        false),
    clerkRunOnCpu: activeClerk.run_on_cpu ?? false,
    workingMemoryTurns: useDefaults
      ? data.default_working_memory_turns
      : (data.user_working_memory_turns ?? data.default_working_memory_turns),
    minWorkingMemoryTurns: useDefaults
      ? (data.default_min_working_memory_turns ?? 4)
      : (data.user_min_working_memory_turns ??
        data.default_min_working_memory_turns ??
        4),
    lodSummaryChunks: useDefaults
      ? (data.default_lod_summary_chunks ?? 6)
      : (data.user_lod_summary_chunks ?? data.default_lod_summary_chunks ?? 6),
    lodImportanceBonus: useDefaults
      ? (data.default_lod_importance_bonus ?? 2)
      : (data.user_lod_importance_bonus ??
        data.default_lod_importance_bonus ??
        2),
    zone2BudgetSharePct: useDefaults
      ? (data.default_zone2_budget_share_pct ?? 45)
      : (data.user_zone2_budget_share_pct ??
        data.default_zone2_budget_share_pct ??
        45),
    recallBudgetProseTokens: useDefaults
      ? (data.default_recall_budget_prose_tokens ?? 450)
      : (data.user_recall_budget_prose_tokens ??
        data.default_recall_budget_prose_tokens ??
        450),
    recallBudgetCognitionTokens: useDefaults
      ? (data.default_recall_budget_cognition_tokens ?? 450)
      : (data.user_recall_budget_cognition_tokens ??
        data.default_recall_budget_cognition_tokens ??
        450),
    maxSceneFlags: useDefaults
      ? (data.default_max_scene_flags ?? 10)
      : (data.user_max_scene_flags ?? data.default_max_scene_flags ?? 10),
    agentDispatchMode: useDefaults
      ? (data.default_agent_dispatch_mode ?? "sequential")
      : (data.user_agent_dispatch_mode ??
        data.default_agent_dispatch_mode ??
        "sequential"),
    personaDisclosureMode: useDefaults
      ? (data.default_persona_disclosure_mode ?? "llm_intent")
      : (data.user_persona_disclosure_mode ??
        data.default_persona_disclosure_mode ??
        "llm_intent"),
    gmModelRole: useDefaults
      ? (data.default_gm_model_role ?? "primary")
      : (data.user_gm_model_role ?? data.default_gm_model_role ?? "primary"),
    gmTemperature: useDefaults
      ? (data.default_gm_temperature ?? 0.5)
      : (data.user_gm_temperature ?? data.default_gm_temperature ?? 0.5),
    gmMaxTokens: useDefaults
      ? (data.default_gm_max_tokens ?? 1024)
      : (data.user_gm_max_tokens ?? data.default_gm_max_tokens ?? 1024),
    gmToolsEnabled: useDefaults
      ? (data.default_gm_tools_enabled ?? false)
      : (data.user_gm_tools_enabled ?? data.default_gm_tools_enabled ?? false),
    gmReasoningEffort: normalizeReasoningEffort(
      useDefaults
        ? data.default_gm_reasoning_effort
        : (data.user_gm_reasoning_effort ?? data.default_gm_reasoning_effort)
    ),
    chapterActorProfile: (() => {
      const src = useDefaults
        ? data.default_chapter_actor_profile
        : (data.user_chapter_actor_profile ?? data.default_chapter_actor_profile);
      return src ? { ...src, samplers: cloneSamplers(src.samplers) } : null;
    })(),
    chapterMaxTokens: useDefaults
      ? (data.default_chapter_max_tokens ?? 4096)
      : (data.user_chapter_max_tokens ?? data.default_chapter_max_tokens ?? 4096),
    chapterContextSize: useDefaults
      ? (data.default_chapter_context_size ?? null)
      : (data.user_chapter_context_size ?? data.default_chapter_context_size ?? null),
    chapterTemperature: useDefaults
      ? (data.default_chapter_temperature ?? 0.7)
      : (data.user_chapter_temperature ?? data.default_chapter_temperature ?? 0.7),
    modelRouting: cloneModelRouting(
      useDefaults
        ? data.default_model_routing
        : (data.user_model_routing ?? data.default_model_routing)
    ),
    activePromptPresetId: data.active_prompt_preset_id ?? null,
  };
}

/** Build the PUT /api/profile/models payload from draft state and loaded settings. */
export function buildUserModelSettingsPayload(
  draft: ProfileModelDraft,
  settings: ProfileModelSettingsResponse
): UserModelSettingsPayload {
  const defaults = getBehaviorDefaultsFromSettings(settings);
  return {
    actor_profile: {
      ...settings.effective_actor_profile,
      provider_id: draft.actorProviderId,
      model: draft.actorModel,
      temperature: draft.actorTemp,
      max_tokens: draft.actorTokens,
      keep_alive_minutes: draft.actorKeepAlive,
      context_size: draft.actorContextSize,
      samplers: canonicalizeSamplers(draft.actorSamplers),
      reasoning_effort: draft.actorReasoningEffort,
    },
    clerk_profile: {
      ...settings.effective_clerk_profile,
      provider_id: draft.clerkProviderId,
      model: draft.clerkModel,
      temperature: draft.clerkTemp,
      max_tokens: draft.clerkTokens,
      run_on_cpu: draft.clerkRunOnCpu,
      keep_alive_minutes: draft.clerkKeepAlive,
      context_size: draft.clerkContextSize,
      reasoning_effort: draft.clerkReasoningEffort,
    },
    working_memory_turns:
      draft.workingMemoryTurns !== defaults.workingMemoryTurns
        ? draft.workingMemoryTurns
        : null,
    active_prompt_preset_id: draft.activePromptPresetId,
    max_scene_flags:
      draft.maxSceneFlags !== defaults.maxSceneFlags
        ? draft.maxSceneFlags
        : null,
    agent_dispatch_mode:
      draft.agentDispatchMode !== defaults.agentDispatchMode
        ? draft.agentDispatchMode
        : null,
    persona_disclosure_mode:
      draft.personaDisclosureMode !== defaults.personaDisclosureMode
        ? draft.personaDisclosureMode
        : null,
    clerk_mirrors_actor: draft.clerkMirrorsActor,
    min_working_memory_turns:
      draft.minWorkingMemoryTurns !== defaults.minWorkingMemoryTurns
        ? draft.minWorkingMemoryTurns
        : null,
    lod_summary_chunks:
      draft.lodSummaryChunks !== defaults.lodSummaryChunks
        ? draft.lodSummaryChunks
        : null,
    lod_importance_bonus:
      draft.lodImportanceBonus !== defaults.lodImportanceBonus
        ? draft.lodImportanceBonus
        : null,
    zone2_budget_share_pct:
      draft.zone2BudgetSharePct !== defaults.zone2BudgetSharePct
        ? draft.zone2BudgetSharePct
        : null,
    recall_budget_prose_tokens:
      draft.recallBudgetProseTokens !== defaults.recallBudgetProseTokens
        ? draft.recallBudgetProseTokens
        : null,
    recall_budget_cognition_tokens:
      draft.recallBudgetCognitionTokens !== defaults.recallBudgetCognitionTokens
        ? draft.recallBudgetCognitionTokens
        : null,
    gm_model_role:
      draft.gmModelRole !== defaults.gmModelRole ? draft.gmModelRole : null,
    gm_temperature:
      draft.gmTemperature !== defaults.gmTemperature ? draft.gmTemperature : null,
    gm_max_tokens:
      draft.gmMaxTokens !== defaults.gmMaxTokens ? draft.gmMaxTokens : null,
    gm_tools_enabled:
      draft.gmToolsEnabled !== defaults.gmToolsEnabled
        ? draft.gmToolsEnabled
        : null,
    gm_reasoning_effort:
      normalizeReasoningEffort(draft.gmReasoningEffort) !==
      normalizeReasoningEffort(defaults.gmReasoningEffort)
        ? draft.gmReasoningEffort
        : null,
    chapter_actor_profile: draft.chapterActorProfile
      ? {
          ...draft.chapterActorProfile,
          samplers: canonicalizeSamplers(draft.chapterActorProfile.samplers),
        }
      : null,
    chapter_max_tokens:
      draft.chapterMaxTokens !== defaults.chapterMaxTokens
        ? draft.chapterMaxTokens
        : null,
    chapter_context_size:
      draft.chapterContextSize !== defaults.chapterContextSize
        ? draft.chapterContextSize
        : null,
    chapter_temperature:
      draft.chapterTemperature !== defaults.chapterTemperature
        ? draft.chapterTemperature
        : null,
    model_routing: draft.modelRouting,
  };
}

/** Canonical payload signature excluding active_prompt_preset_id (saved directly by PromptPresetsManager). */
export function serializeProfileModelPayload(
  payload: UserModelSettingsPayload
): string {
  return JSON.stringify({
    actor_profile: payload.actor_profile
      ? {
          provider_id: payload.actor_profile.provider_id ?? null,
          model: payload.actor_profile.model,
          temperature: payload.actor_profile.temperature,
          max_tokens: payload.actor_profile.max_tokens,
          keep_alive_minutes: payload.actor_profile.keep_alive_minutes ?? 30,
          context_size:
            payload.actor_profile.context_size ?? FALLBACK_ACTOR_CONTEXT_SIZE,
          samplers: canonicalizeSamplers(payload.actor_profile.samplers),
          reasoning_effort: normalizeReasoningEffort(payload.actor_profile.reasoning_effort),
        }
      : null,
    clerk_profile: payload.clerk_profile
      ? {
          provider_id: payload.clerk_profile.provider_id ?? null,
          model: payload.clerk_profile.model,
          temperature: payload.clerk_profile.temperature,
          max_tokens: payload.clerk_profile.max_tokens,
          run_on_cpu: payload.clerk_profile.run_on_cpu ?? false,
          keep_alive_minutes: payload.clerk_profile.keep_alive_minutes ?? 30,
          context_size:
            payload.clerk_profile.context_size ?? FALLBACK_CLERK_CONTEXT_SIZE,
          reasoning_effort: normalizeReasoningEffort(payload.clerk_profile.reasoning_effort),
        }
      : null,
    working_memory_turns: payload.working_memory_turns ?? null,
    max_scene_flags: payload.max_scene_flags ?? null,
    agent_dispatch_mode: payload.agent_dispatch_mode ?? null,
    persona_disclosure_mode: payload.persona_disclosure_mode ?? null,
    clerk_mirrors_actor: payload.clerk_mirrors_actor ?? null,
    min_working_memory_turns: payload.min_working_memory_turns ?? null,
    lod_summary_chunks: payload.lod_summary_chunks ?? null,
    lod_importance_bonus: payload.lod_importance_bonus ?? null,
    zone2_budget_share_pct: payload.zone2_budget_share_pct ?? null,
    recall_budget_prose_tokens: payload.recall_budget_prose_tokens ?? null,
    recall_budget_cognition_tokens:
      payload.recall_budget_cognition_tokens ?? null,
    gm_model_role: payload.gm_model_role ?? null,
    gm_temperature: payload.gm_temperature ?? null,
    gm_max_tokens: payload.gm_max_tokens ?? null,
    gm_tools_enabled: payload.gm_tools_enabled ?? null,
    gm_reasoning_effort: payload.gm_reasoning_effort ?? null,
    chapter_actor_profile: payload.chapter_actor_profile
      ? {
          provider_id: payload.chapter_actor_profile.provider_id ?? null,
          model: payload.chapter_actor_profile.model,
          samplers: canonicalizeSamplers(payload.chapter_actor_profile.samplers),
          reasoning_effort: normalizeReasoningEffort(payload.chapter_actor_profile.reasoning_effort),
        }
      : null,
    chapter_max_tokens: payload.chapter_max_tokens ?? null,
    chapter_context_size: payload.chapter_context_size ?? null,
    chapter_temperature: payload.chapter_temperature ?? null,
    model_routing: cloneModelRouting(payload.model_routing),
  });
}

/** Return true only when model and behavior changes are allowed, valid, and safe to persist. */
export function canAutoSaveProfileModels(opts: {
  modelLoading: boolean;
  allowUserModelOverrides: boolean;
  singleUserMode?: boolean;
  modelsDeckInvalid: number;
  behaviorInvalid?: number;
  providerCount: number;
  actorProviderId: string | null;
  actorModel: string;
  clerkMirrorsActor: boolean;
  clerkProviderId: string | null;
  clerkModel: string;
  chapterActorProfile?: ModelProfile | null;
}): boolean {
  if (opts.modelLoading || (!opts.allowUserModelOverrides && !opts.singleUserMode)) {
    return false;
  }
  if (opts.modelsDeckInvalid > 0 || (opts.behaviorInvalid ?? 0) > 0) {
    return false;
  }
  if (!opts.singleUserMode && opts.providerCount > 0) {
    if (!opts.actorProviderId || !opts.actorModel) {
      return false;
    }
    if (!opts.clerkMirrorsActor && (!opts.clerkProviderId || !opts.clerkModel)) {
      return false;
    }
    if (
      opts.chapterActorProfile &&
      (!opts.chapterActorProfile.provider_id ||
        !opts.chapterActorProfile.model.trim())
    ) {
      return false;
    }
  }
  return true;
}

/** Determine whether the user's Actor profile differs from system defaults. */
export function isActorProfileOverridden(
  modelSettings: ProfileModelSettingsResponse | null,
  draft: ProfileModelDraft,
  fallbackActorContextSize = FALLBACK_ACTOR_CONTEXT_SIZE
): boolean {
  if (!modelSettings) return false;
  const def = modelSettings.default_actor_profile;
  return (
    Boolean(modelSettings.user_actor_profile) ||
    draft.actorModel !== def.model ||
    (draft.actorProviderId ?? null) !== (def.provider_id ?? null) ||
    draft.actorTemp !== def.temperature ||
    draft.actorTokens !== def.max_tokens ||
    draft.actorContextSize !== (def.context_size ?? fallbackActorContextSize) ||
    !samplersEqual(draft.actorSamplers, def.samplers) ||
    draft.actorReasoningEffort !== normalizeReasoningEffort(def.reasoning_effort)
  );
}

/** Determine whether a chapter model override differs from defaults (including samplers). */
export function isChapterProfileChanged(
  current: ModelProfile | null | undefined,
  defaults: ModelProfile | null | undefined
): boolean {
  if ((current == null) !== (defaults == null)) return true;
  if (!current || !defaults) return false;
  return (
    (current.provider_id ?? null) !== (defaults.provider_id ?? null) ||
    (current.model ?? "") !== (defaults.model ?? "") ||
    !samplersEqual(current.samplers, defaults.samplers) ||
    normalizeReasoningEffort(current.reasoning_effort) !==
      normalizeReasoningEffort(defaults.reasoning_effort)
  );
}

/** Human-readable label for EffectiveWarning role codes. */
export function formatModelWarningRoleLabel(
  role: EffectiveWarning["role"]
): string {
  switch (role) {
    case "chapter_actor":
      return "Chapter Novelization";
    case "routing_classifier":
      return "routing classifier";
    case "routing_actor":
      return "routing rule actor";
    case "routing_clerk":
      return "routing rule clerk";
    default:
      return role;
  }
}

/** Human-readable reason phrase for an EffectiveWarning failure code. */
export function formatModelWarningReason(
  code: EffectiveWarning["code"]
): string {
  switch (code) {
    case "byop_disabled":
      return "personal providers are disabled";
    case "browser_storage_disabled":
      return "browser-stored provider credentials are disabled";
    case "disabled":
      return "the provider is disabled";
    case "missing_provider":
      return "no provider selected";
    default:
      return "the provider is gone";
  }
}

/** Build the complete user-facing alert message for an EffectiveWarning entry. */
export function formatModelWarningMessage(
  w: EffectiveWarning,
  fallbackTail = "The system default is used until you choose again."
): string {
  const detailSuffix = w.detail ? ` (${w.detail})` : "";
  return `Your saved ${formatModelWarningRoleLabel(w.role)}${detailSuffix} choice is not usable (${formatModelWarningReason(w.code)}). ${fallbackTail}`;
}

export interface ProfileBehaviorDefaults {
  workingMemoryTurns: number;
  minWorkingMemoryTurns: number;
  lodSummaryChunks: number;
  lodImportanceBonus: number;
  zone2BudgetSharePct: number;
  recallBudgetProseTokens: number;
  recallBudgetCognitionTokens: number;
  maxSceneFlags: number;
  agentDispatchMode: AgentDispatchMode;
  personaDisclosureMode: DisclosureDetectionMode;
  gmModelRole: "primary" | "clerk";
  gmTemperature: number;
  gmMaxTokens: number;
  gmToolsEnabled: boolean;
  gmReasoningEffort: ReasoningEffort;
  chapterActorProfile: ModelProfile | null;
  chapterMaxTokens: number;
  chapterContextSize: number | null;
  chapterTemperature: number;
}

export const FALLBACK_BEHAVIOR_DEFAULTS: ProfileBehaviorDefaults = {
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
  gmReasoningEffort: "auto",
  chapterActorProfile: null,
  chapterMaxTokens: 4096,
  chapterContextSize: null,
  chapterTemperature: 0.7,
};

/** Derive baseline ProfileBehaviorDefaults from a fetched ProfileModelSettingsResponse. */
export function getBehaviorDefaultsFromSettings(
  settings: ProfileModelSettingsResponse | null
): ProfileBehaviorDefaults {
  if (!settings) return FALLBACK_BEHAVIOR_DEFAULTS;
  return {
    workingMemoryTurns: settings.default_working_memory_turns,
    minWorkingMemoryTurns: settings.default_min_working_memory_turns ?? 4,
    lodSummaryChunks: settings.default_lod_summary_chunks ?? 6,
    lodImportanceBonus: settings.default_lod_importance_bonus ?? 2,
    zone2BudgetSharePct: settings.default_zone2_budget_share_pct ?? 45,
    recallBudgetProseTokens: settings.default_recall_budget_prose_tokens ?? 450,
    recallBudgetCognitionTokens:
      settings.default_recall_budget_cognition_tokens ?? 450,
    maxSceneFlags: settings.default_max_scene_flags ?? 10,
    agentDispatchMode: settings.default_agent_dispatch_mode ?? "sequential",
    personaDisclosureMode:
      settings.default_persona_disclosure_mode ?? "llm_intent",
    gmModelRole: settings.default_gm_model_role ?? "primary",
    gmTemperature: settings.default_gm_temperature ?? 0.5,
    gmMaxTokens: settings.default_gm_max_tokens ?? 1024,
    gmToolsEnabled: settings.default_gm_tools_enabled ?? false,
    gmReasoningEffort: normalizeReasoningEffort(settings.default_gm_reasoning_effort),
    chapterActorProfile: settings.default_chapter_actor_profile ?? null,
    chapterMaxTokens: settings.default_chapter_max_tokens ?? 4096,
    chapterContextSize: settings.default_chapter_context_size ?? null,
    chapterTemperature: settings.default_chapter_temperature ?? 0.7,
  };
}

/** Extract ProfileBehaviorDefaults-shaped values from a ProfileModelDraft. */
export function buildBehaviorValuesFromDraft(
  draft: ProfileModelDraft
): ProfileBehaviorDefaults {
  return {
    workingMemoryTurns: draft.workingMemoryTurns,
    minWorkingMemoryTurns: draft.minWorkingMemoryTurns,
    lodSummaryChunks: draft.lodSummaryChunks,
    lodImportanceBonus: draft.lodImportanceBonus,
    zone2BudgetSharePct: draft.zone2BudgetSharePct,
    recallBudgetProseTokens: draft.recallBudgetProseTokens,
    recallBudgetCognitionTokens: draft.recallBudgetCognitionTokens,
    maxSceneFlags: draft.maxSceneFlags,
    agentDispatchMode: draft.agentDispatchMode,
    personaDisclosureMode: draft.personaDisclosureMode,
    gmModelRole: draft.gmModelRole,
    gmTemperature: draft.gmTemperature,
    gmMaxTokens: draft.gmMaxTokens,
    gmToolsEnabled: draft.gmToolsEnabled,
    gmReasoningEffort: draft.gmReasoningEffort,
    chapterActorProfile: draft.chapterActorProfile,
    chapterMaxTokens: draft.chapterMaxTokens,
    chapterContextSize: draft.chapterContextSize,
    chapterTemperature: draft.chapterTemperature,
  };
}
