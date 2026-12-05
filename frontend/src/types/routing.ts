import type { ModelProfile, ProviderColor } from "./providers";

export type RoutingScope = "actor_only" | "actor_and_clerk";

export type NarrativeModeTrigger =
  | "describe"
  | "advance"
  | "complication"
  | "custom";

export type RoutingMatchSource =
  | "primary"
  | "fast_trigger"
  | "classifier_phase1"
  | "classifier_standalone"
  | "sticky_cooldown"
  | "reactive_fallback"
  | "campaign_pinned"
  | "turn_override"
  | "chapter_inherited"
  | "chapter_default";

export type RoutingClassifierMode =
  | "phase1_piggyback"
  | "standalone"
  | "skipped";

export type CampaignRoutingMode = "auto" | "off" | "pinned";

export const MAX_ROUTING_RULES = 16;

export interface ModelRoutingRule {
  id: string;
  name: string;
  enabled: boolean;
  condition: string;
  confidence_threshold: number;
  fast_trigger_keywords: string[];
  fast_trigger_narrative_modes: NarrativeModeTrigger[];
  actor_profile: ModelProfile;
  scope: RoutingScope;
  clerk_profile?: ModelProfile | null;
  cooldown_turns: number;
  prompt_addendum: string;
  strict_no_primary_fallback: boolean;
}

export interface ModelRoutingConfig {
  enabled: boolean;
  classifier_profile?: ModelProfile | null;
  fallback_rule_id?: string | null;
  rules: ModelRoutingRule[];
}

export interface RuleClassificationScore {
  rule_id: string;
  confidence: number;
  reason: string;
}

export interface RuleClassificationSnapshot {
  rule_id: string;
  rule_name: string;
  confidence: number;
  threshold: number;
  strict: boolean;
  passed: boolean;
  reason: string;
}

export interface TurnRoutingDecision {
  source: RoutingMatchSource;
  rule_id?: string | null;
  rule_name?: string | null;
  scope: RoutingScope;
  confidence?: number | null;
  reason: string;
  sticky_cooldown_remaining: number;
  fallback_triggered: boolean;
  fallback_reason?: string | null;
  warning?: string | null;
  actor_model: string;
  actor_provider_name?: string | null;
  actor_provider_color?: ProviderColor | null;
  clerk_swapped: boolean;
  classification_scores?: RuleClassificationSnapshot[];
  classifier_mode?: RoutingClassifierMode | null;
  classifier_model?: string | null;
  classifier_latency_ms?: number | null;
  sticky_preemption_blocked_rule_name?: string | null;
}

export interface RoutingTestRequest {
  user_message: string;
  recent_turns_excerpt?: string;
  narrative_mode?: "standard" | NarrativeModeTrigger;
  draft_config?: ModelRoutingConfig | null;
}

export interface RoutingTestResponse {
  winning_rule_id?: string | null;
  winning_rule_name?: string | null;
  source: RoutingMatchSource;
  scores: RuleClassificationScore[];
  latency_ms: number;
  classifier_model: string;
  warning?: string | null;
}

export interface StarterRoutingTemplate {
  template_key: string;
  name: string;
  description: string;
  condition: string;
  confidence_threshold: number;
  fast_trigger_keywords: string[];
  fast_trigger_narrative_modes: NarrativeModeTrigger[];
  scope: RoutingScope;
  cooldown_turns: number;
  prompt_addendum: string;
  strict_no_primary_fallback: boolean;
}

export const STARTER_ROUTING_TEMPLATES: readonly StarterRoutingTemplate[] = [
  {
    template_key: "mature_intimate",
    name: "Mature / Intimate",
    description:
      "Route romantic, sensual, or explicit adult intimacy scenes to a permissive prose model.",
    condition:
      "The scene or player message involves consensual adult romance, strong sensual tension, sexual intimacy, or explicit physical affection.",
    confidence_threshold: 0.7,
    fast_trigger_keywords: [],
    fast_trigger_narrative_modes: [],
    scope: "actor_and_clerk",
    cooldown_turns: 3,
    prompt_addendum:
      "Write with emotional authenticity, sensory specificity, and natural character voice without breaking immersion.",
    strict_no_primary_fallback: true,
  },
  {
    template_key: "gritty_violence_horror",
    name: "Gritty Violence & Horror",
    description:
      "Route visceral combat, graphic injury, body horror, or brutal survival tension.",
    condition:
      "The scene or player message depicts graphic combat violence, visceral injuries, gore, body horror, interrogation brutality, or intense physical peril.",
    confidence_threshold: 0.7,
    fast_trigger_keywords: [],
    fast_trigger_narrative_modes: [],
    scope: "actor_only",
    cooldown_turns: 3,
    prompt_addendum:
      "Depict physical consequences, tension, and atmosphere vividly and unsentimentally.",
    strict_no_primary_fallback: false,
  },
  {
    template_key: "dark_themes_moral_dilemmas",
    name: "Dark Themes / Moral Dilemmas",
    description:
      "Route psychological darkness, coercion, criminal underworld plots, or morally grey antagonism.",
    condition:
      "The scene involves dark psychological themes, coercion, extortion, criminal underworld activities, trauma, or stark moral ambiguity.",
    confidence_threshold: 0.7,
    fast_trigger_keywords: [],
    fast_trigger_narrative_modes: [],
    scope: "actor_only",
    cooldown_turns: 3,
    prompt_addendum:
      "Stay grounded in character psychology and grey realism; avoid preachy moralizing.",
    strict_no_primary_fallback: false,
  },
  {
    template_key: "high_stakes_climax",
    name: "High-Stakes Climax / Strategy",
    description:
      "Route pivotal confrontations, tactical standoffs, or intricate intrigue up to a stronger model.",
    condition:
      "The scene reaches a major story climax, multi-party tactical standoff, high-stakes negotiation, or complex political/investigative turning point requiring sharp continuity.",
    confidence_threshold: 0.75,
    fast_trigger_keywords: [],
    fast_trigger_narrative_modes: [],
    scope: "actor_only",
    cooldown_turns: 1,
    prompt_addendum:
      "Track every present character's leverage, spatial positioning, and long-arc stakes carefully.",
    strict_no_primary_fallback: false,
  },
];
